"""SourceConnector 인터페이스 + 어댑터.

플래너는 소스의 *종류*를 모른다 — 오직 이 인터페이스만 안다. 그래서 나중에 목을
실제 MCP(Snowflake/Athena/Postgres) 커넥터로 교체해도 플래너는 그대로다.

- SourceConnector      : 추상 인터페이스 (list_tables/describe/sample/run_query)
- MockConnector        : SQLite 백엔드지만 '자기 소스 테이블만' 허용 → 격리 재현
- SnowflakeConnector   : 실제 mcp-snowflake 호출 지점 (stub)
- AthenaGlueConnector  : 실제 mcp-athena 호출 지점 (stub)

격리(isolation)가 핵심: MockConnector 는 다른 소스의 테이블을 SQL에 쓰면 거부한다.
→ 크로스소스 조인을 하나의 SQL 로 밀어넣는 시도가 *실제로* 실패한다(목이지만 동작은 진짜).

설계: docs/megs/FEDERATED_SEMANTIC_LAYER.md  (§5 커넥터 시임)
"""
from __future__ import annotations
import re
import sqlite3
from typing import Protocol

from . import sources as S


class ConnectorError(RuntimeError):
    pass


class SourceConnector(Protocol):
    source_id: str
    dialect: str

    def list_tables(self) -> list[str]: ...
    def describe(self, table: str) -> list[dict]: ...
    def sample(self, table: str, n: int = 3) -> list[dict]: ...
    def run_query(self, sql: str) -> dict: ...   # {columns, rows}


# 테이블명 토큰 추출 (격리 검사용) — 대문자 + 밑줄로 된 식별자
_TABLE_TOKEN = re.compile(r"\b([A-Z][A-Z0-9_]{3,})\b")


class MockConnector:
    """SQLite 백엔드 목 커넥터. 자기 소스 테이블만 노출·허용한다.

    실제 이종 소스처럼 행동: 다른 소스 테이블을 참조하는 SQL 은 거부.
    """

    def __init__(self, source_id: str, db_path: str):
        self.source_id = source_id
        self.db_path = db_path
        meta = S.SOURCES.get(source_id, {})
        self.dialect = meta.get("dialect", "sqlite")
        self.label = meta.get("label", source_id)
        # 이 소스가 소유한 테이블 집합
        self.own_tables = {t for t, sid in S.TABLE_SOURCE.items() if sid == source_id}

    # -- 메타 --
    def list_tables(self) -> list[str]:
        return sorted(self.own_tables)

    def describe(self, table: str) -> list[dict]:
        self._assert_owns(table)
        con = sqlite3.connect(self.db_path)
        try:
            info = con.execute(f'PRAGMA table_info("{table}")').fetchall()
            return [{"name": c[1], "type": c[2], "pk": bool(c[5])} for c in info]
        finally:
            con.close()

    def sample(self, table: str, n: int = 3) -> list[dict]:
        self._assert_owns(table)
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(f'SELECT * FROM "{table}" LIMIT {int(n)}').fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()

    # -- 실행 --
    def run_query(self, sql: str) -> dict:
        """SELECT 실행. 단, SQL 이 참조하는 테이블이 모두 이 소스 소유여야 한다."""
        self._assert_readonly(sql)
        self._assert_isolation(sql)
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchall()]
            return {"columns": cols, "rows": rows, "count": len(rows),
                    "source": self.source_id, "dialect": self.dialect}
        except sqlite3.Error as e:
            raise ConnectorError(f"[{self.label}] SQL 실행 실패: {e}") from e
        finally:
            con.close()

    # -- 가드 --
    def _assert_owns(self, table: str):
        if table not in self.own_tables:
            raise ConnectorError(
                f"[{self.label}] 테이블 '{table}' 은 이 소스에 없습니다. "
                f"(보유: {sorted(self.own_tables)})")

    def _assert_readonly(self, sql: str):
        low = sql.strip().lower()
        if not low.startswith(("select", "with")):
            raise ConnectorError("SELECT/WITH 만 허용됩니다.")
        if any(k in low.split() for k in
               ("insert", "update", "delete", "drop", "alter", "create", "attach", "pragma")):
            raise ConnectorError("쓰기/DDL 은 허용되지 않습니다.")

    def _assert_isolation(self, sql: str):
        """SQL 이 참조하는 대문자 테이블 토큰이 전부 이 소스 소유인지 검사.

        다른 소스 테이블을 조인하려 하면 여기서 막힌다 = '이종 조인은 단일 SQL 로 불가'.
        """
        referenced = {tok for tok in _TABLE_TOKEN.findall(sql)
                      if tok in S.TABLE_SOURCE}          # 알려진 테이블만 검사
        foreign = referenced - self.own_tables
        if foreign:
            owners = {t: S.SOURCES[S.TABLE_SOURCE[t]]["label"] for t in foreign}
            raise ConnectorError(
                f"[{self.label}] 격리 위반: 다른 소스의 테이블 {owners} 을(를) "
                f"이 소스 SQL 에서 직접 조인할 수 없습니다.")


# ---- 실 소스 커넥터 스텁 (나중에 MCP 로 채운다) -------------------------
class SnowflakeConnector:
    """실제 Snowflake 연결 지점. mcp-snowflake 툴 호출로 채운다. (TODO)"""
    def __init__(self, source_id: str, **cfg):
        self.source_id = source_id
        self.dialect = "snowflake"
        self.cfg = cfg

    def _todo(self, *a, **k):
        raise NotImplementedError(
            "SnowflakeConnector: mcp-snowflake 커넥터 연결 필요. "
            "list_tables/describe/sample/run_query 를 MCP 호출로 구현하세요.")

    list_tables = describe = sample = run_query = _todo


class AthenaGlueConnector:
    """실제 S3 Table / Glue Catalog 연결 지점. mcp-athena 툴 호출로 채운다. (TODO)"""
    def __init__(self, source_id: str, **cfg):
        self.source_id = source_id
        self.dialect = "trino"
        self.cfg = cfg

    def _todo(self, *a, **k):
        raise NotImplementedError(
            "AthenaGlueConnector: mcp-athena 커넥터 연결 필요.")

    list_tables = describe = sample = run_query = _todo


# ---- 팩토리 -------------------------------------------------------------
_CONNECTOR_KINDS = {
    "mock": MockConnector,
    "snowflake": SnowflakeConnector,
    "athena": AthenaGlueConnector,
}


def make_connectors(db_path: str) -> dict[str, SourceConnector]:
    """레지스트리에 정의된 소스마다 커넥터 인스턴스를 만든다.

    데모에서는 전부 MockConnector(같은 SQLite, 소스별 격리)로 만든다.
    실 운영에서는 SOURCES[*].connector 값에 따라 실제 MCP 커넥터로 교체.
    """
    conns: dict[str, SourceConnector] = {}
    for sid, meta in S.SOURCES.items():
        kind = meta.get("connector", "mock")
        if kind == "mock":
            conns[sid] = MockConnector(sid, db_path)
        else:
            cls = _CONNECTOR_KINDS.get(kind, MockConnector)
            conns[sid] = cls(sid)
    return conns
