"""스마일게이트(카제나/CZN) 실제 스키마 시드 — SG_ prefix 로 논리 분리.

MEGS Studio 데모 테이블(기존)은 그대로 두고, 스마일게이트가 공유한 실제 테이블 명세서
(20260625_테이블명세서_POC대상테이블 / 카제나·표준DW 샘플쿼리)를 기반으로
SG_ prefix 테이블을 같은 SQLite 에 추가한다. 두 고객이 한 그래프에 공존하되 분리된다.

실제 명세서를 최대한 따르되 데모 안정성을 위해 핵심 컬럼만 추린다:
- SG_CZN_COMN_USER_MST      : 카제나 공통유저마스터 (AU_FLAG/PU_FLAG/EXPT_USER_YN 등 실제 규칙)
- SG_CZN_COMN_CHARACTER_MST : 카제나 공통캐릭터마스터
- SG_COMN_SALES_TXN         : 공통매출내역 (게임 통합 — GAME_ID 조건 방식)
- SG_CZN_CUSTOM_GACHA_TXN   : 커스텀 가챠내역 (인게임 확률형)
- SG_CZN_CUSTOM_BIZ_USER_TXN: 커스텀 사업유저내역 (BIZ_AU_FLAG)

실무 규칙(샘플쿼리 반영):
- 표준 AU = AU_FLAG=1 AND EXPT_USER_YN='N'
- PU     = PU_FLAG=1
- 사업 AU = BIZ_AU_FLAG=1 (별도 테이블)
- 매출은 게임 통합 테이블에 GAME_ID='STOVE_CHAOSZERO' 조건
"""
from __future__ import annotations
import os
import random
import sqlite3
import datetime as dt

random.seed(77)  # MEGS(42)와 다른 시드 — 독립 데이터

# ---- 실제 명세서 기반 스키마 (SG_ prefix) ------------------------------
SCHEMA: list[dict] = [
    {
        "table": "SG_CZN_COMN_USER_MST", "korean": "카제나_공통유저마스터", "layer": "SG Game DW · RDB",
        "comment": "[스마일게이트/카제나] 게임 유저 마스터 (표준 집계 대상, %GAME%=CZN)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자 (파티션·PK)"),
            ("GUID", "TEXT", "GUID", "플랫폼 발급 유저 유니크 ID (PK)"),
            ("GAME_ID", "TEXT", "게임아이디", "STOVE_CHAOSZERO"),
            ("USER_TYPE_ITG_CD", "TEXT", "유저유형통합코드", "NRU/RETAIN/RETURN/CHURN"),
            ("FIRST_CONN_COUNTRY_CD", "TEXT", "최초접속국가코드", "ISO 국가코드"),
            ("LAST_CONN_OS_ITG_CD", "TEXT", "최종접속OS통합코드", "PC/IOS/AOS"),
            ("LAST_CONN_SERVER_CD", "TEXT", "최종접속서버코드", "게임 서버"),
            ("MAX_LEVEL", "INTEGER", "최대레벨", "보유 캐릭터 최대 레벨"),
            ("AU_FLAG", "INTEGER", "AU플래그", "표준 활성유저 여부 (1: 당일 접속)"),
            ("PU_FLAG", "INTEGER", "PU플래그", "결제유저 여부 (1: 당일 결제)"),
            ("ACM_PAYMT_AMT", "REAL", "누적결제금액", "누적 결제액"),
            ("ACM_CONN_DCNT", "INTEGER", "누적접속일수", "누적 접속 일수"),
            ("EXPT_USER_YN", "TEXT", "제외유저여부", "집계 제외 대상 (Y: 화이트리스트 등 제외, N: 정상)"),
        ],
    },
    {
        "table": "SG_CZN_COMN_CHARACTER_MST", "korean": "카제나_공통캐릭터마스터", "layer": "SG Game DW · RDB",
        "comment": "[스마일게이트/카제나] 캐릭터 마스터 (1 유저 : N 캐릭터, PK=CUID+SERVER_CD)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("CUID", "TEXT", "CUID", "캐릭터 고유 ID (PK)"),
            ("SERVER_CD", "TEXT", "서버코드", "게임 서버 (PK)"),
            ("GUID", "TEXT", "GUID", "소유 유저 통합 ID (FK)"),
            ("USER_TYPE_ITG_CD", "TEXT", "유저유형통합코드", "NRU/RETAIN/RETURN/CHURN"),
            ("LEVEL", "INTEGER", "레벨", "캐릭터 레벨"),
            ("CLASS_CD", "TEXT", "직업코드", "캐릭터 직업"),
            ("AU_FLAG", "INTEGER", "AU플래그", "캐릭터 활성 여부"),
            ("EXPT_USER_YN", "TEXT", "제외유저여부", "집계 제외 대상 (Y/N)"),
        ],
    },
    {
        "table": "SG_COMN_SALES_TXN", "korean": "공통매출내역", "layer": "SG Sales · Snowflake",
        "comment": "[스마일게이트] 게임 통합 결제 트랜잭션 (게임 구분은 GAME_ID 조건)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "매출 집계 기준일자"),
            ("GAME_ID", "TEXT", "게임아이디", "STOVE_CHAOSZERO/STOVE_BUBBLYZ/LORDNINE 등"),
            ("PAYMT_TRANSAC_ID", "TEXT", "결제트랜잭션아이디", "결제 트랜잭션 단위 ID (PK)"),
            ("GUID", "TEXT", "GUID", "유저 통합 ID"),
            ("COUNTRY_CD", "TEXT", "국가코드", "결제 국가"),
            ("PAYMT_MARKET_ITG_CD", "TEXT", "결제마켓통합코드", "GOOGLE_PLAY/APPLE_APP_STORE 등"),
            ("PRODUCT_ID", "TEXT", "상품아이디", "구매 상품 ID"),
            ("PAYMT_AMT", "REAL", "결제금액", "실 결제 금액"),
            ("PAYMT_DTM", "TEXT", "결제일시", "결제 발생 일시"),
            ("EXPT_USER_YN", "TEXT", "제외유저여부", "집계 제외 대상 (Y/N)"),
        ],
    },
    {
        "table": "SG_CZN_CUSTOM_GACHA_TXN", "korean": "카제나_커스텀가챠내역", "layer": "SG Custom · S3/Glue",
        "comment": "[스마일게이트/카제나] 확률형 아이템(가챠) 뽑기 로그",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("GUID", "TEXT", "GUID", "유저 통합 ID (FK)"),
            ("CUID", "TEXT", "CUID", "캐릭터 고유 ID"),
            ("GACHA_ID", "TEXT", "가챠아이디", "가챠 상품 ID"),
            ("GACHA_GRADE_CD", "TEXT", "가챠등급코드", "획득 결과 등급 (NORMAL/RARE/EPIC/LEGEND)"),
            ("GACHA_CNT", "INTEGER", "가챠횟수", "뽑기 횟수"),
            ("USE_GOODS_CD", "TEXT", "사용재화코드", "소모한 재화 (PAID_GEM/FREE_GEM/TICKET)"),
            ("GACHA_DTM", "TEXT", "가챠일시", "뽑기 발생 일시"),
        ],
    },
    {
        "table": "SG_CZN_CUSTOM_BIZ_USER_TXN", "korean": "카제나_커스텀사업유저내역", "layer": "SG Custom · S3/Glue",
        "comment": "[스마일게이트/카제나] 사업 지표용 유저 내역 (사업 AU 기준)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("GUID", "TEXT", "GUID", "유저 통합 ID (FK)"),
            ("BIZ_AU_FLAG", "INTEGER", "사업AU플래그", "사업 기준 활성유저 여부 (1: 사업 AU)"),
            ("BIZ_PU_FLAG", "INTEGER", "사업PU플래그", "사업 기준 결제유저 여부"),
            ("EXPT_USER_YN", "TEXT", "제외유저여부", "집계 제외 대상 (Y/N)"),
        ],
    },
]

# ---- 코드값 풀 (카제나 중심, 실제 값 반영) ------------------------------
SG_GAMES = ["STOVE_CHAOSZERO", "STOVE_BUBBLYZ", "LORDNINE"]  # 매출 테이블 GAME_ID
COUNTRIES = ["KR", "JP", "US", "TW", "TH", "DE"]
OS = ["PC", "IOS", "AOS"]
MARKETS = ["GOOGLE_PLAY", "APPLE_APP_STORE", "PC_MARKET", "MYCARD_STORE"]
SERVERS = ["WORLD_LIVE_ASIA", "WORLD_LIVE_GLOBAL", "WORLD_LIVE_KR", "WORLD_LIVE_JP"]
USER_TYPES = ["NRU", "RETAIN", "RETURN", "CHURN"]
CLASSES = ["WARRIOR", "MAGE", "ARCHER", "ASSASSIN", "HEALER"]
GACHA_GRADES = ["NORMAL", "RARE", "EPIC", "LEGEND"]
GACHA_GOODS = ["PAID_GEM", "FREE_GEM", "TICKET"]
PRODUCTS = ["GACHA_10", "GACHA_1", "GEM_PACK_S", "GEM_PACK_L", "BATTLE_PASS", "STARTER_PKG"]


def _rand_dt(days_back_max=60):
    d = dt.datetime(2026, 6, 26) - dt.timedelta(
        days=random.randint(0, days_back_max),
        hours=random.randint(0, 23), minutes=random.randint(0, 59))
    return d.strftime("%Y-%m-%d %H:%M:%S")


def build(db_path: str, n_users: int = 100) -> dict:
    """기존 DB에 SG_ 테이블을 추가(append). 기존 테이블은 건드리지 않는다."""
    con = sqlite3.connect(db_path)
    cur = con.cursor()

    # 기존 SG_ 테이블만 드롭 후 재생성 (MEGS 테이블은 보존)
    for t in SCHEMA:
        cur.execute(f'DROP TABLE IF EXISTS "{t["table"]}"')
        cols = ", ".join(f'"{c[0]}" {c[1]}' for c in t["columns"])
        cur.execute(f'CREATE TABLE "{t["table"]}" ({cols})')

    base_dt = "2026-06-26"
    users, chars, sales, gacha, biz = [], [], [], [], []

    for i in range(n_users):
        guid = f"200{25000000 + i}"          # 실제 예시(20025425375) 형태
        game_id = "STOVE_CHAOSZERO"          # 유저 마스터는 카제나 전용
        utype = random.choices(USER_TYPES, weights=[15, 45, 20, 20])[0]
        country = random.choice(COUNTRIES)
        os_cd = random.choice(OS)
        server = random.choice(SERVERS)
        max_level = random.randint(1, 70)
        is_au = 1 if random.random() < 0.6 else 0
        is_pu = 1 if random.random() < 0.3 else 0
        expt = "Y" if random.random() < 0.05 else "N"   # 5% 화이트리스트 제외
        conn_days = random.randint(1, 200)

        acm_amt = 0
        if is_pu:
            for _ in range(random.randint(1, 20)):
                amt = random.choice([1200, 3300, 9900, 29000, 49000, 99000])
                acm_amt += amt
                sales.append((
                    base_dt, random.choice(SG_GAMES), f"TX{random.randint(10**15,10**16-1)}",
                    guid, country, random.choice(MARKETS), random.choice(PRODUCTS),
                    amt, _rand_dt(30), random.choice(["N", "N", "N", expt])))

        users.append((
            base_dt, guid, game_id, utype, country, os_cd, server,
            max_level, is_au, is_pu, acm_amt, conn_days, expt))

        # 캐릭터 1~3
        for c in range(random.randint(1, 3)):
            cuid = f"1000{i:05d}{c}"
            chars.append((
                base_dt, cuid, server, guid, utype,
                random.randint(1, max_level), random.choice(CLASSES),
                is_au, expt))
            # 가챠 로그 (캐릭터별 0~10회)
            for _ in range(random.randint(0, 10)):
                gacha.append((
                    base_dt, guid, cuid, random.choice(PRODUCTS[:2]),
                    random.choices(GACHA_GRADES, weights=[50, 30, 15, 5])[0],
                    random.choice([1, 10]), random.choice(GACHA_GOODS), _rand_dt(30)))

        # 사업 유저 내역 (표준 AU와 다른 기준)
        biz_au = 1 if (is_au and random.random() < 0.85) else (1 if random.random() < 0.1 else 0)
        biz.append((base_dt, guid, biz_au, is_pu, expt))

    cur.executemany('INSERT INTO SG_CZN_COMN_USER_MST VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', users)
    cur.executemany('INSERT INTO SG_CZN_COMN_CHARACTER_MST VALUES (?,?,?,?,?,?,?,?,?)', chars)
    cur.executemany('INSERT INTO SG_COMN_SALES_TXN VALUES (?,?,?,?,?,?,?,?,?,?)', sales)
    cur.executemany('INSERT INTO SG_CZN_CUSTOM_GACHA_TXN VALUES (?,?,?,?,?,?,?,?)', gacha)
    cur.executemany('INSERT INTO SG_CZN_CUSTOM_BIZ_USER_TXN VALUES (?,?,?,?,?)', biz)

    con.commit()
    counts = {}
    for t in SCHEMA:
        counts[t["table"]] = cur.execute(f'SELECT COUNT(*) FROM "{t["table"]}"').fetchone()[0]
    con.close()
    return {"ok": True, "db_path": db_path, "counts": counts}
