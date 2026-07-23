"""MEGS Studio 데모용 내부 소스 DB (SQLite) 시드.

실제 게임 데이터 소스를 축약해 SQLite로 재현한다. 단, 고객 환경은 하나의 DW가 아니라
여러 이종(異種) 소스에 흩어져 있다는 전제다. 그래서 각 테이블에는 "어느 소스 시스템에
속하는가"(source)를 표시한다:

  · Game DW (RDB / PostgreSQL)   — 유저·캐릭터·디바이스 마스터
  · Sales (Snowflake)            — 결제 트랜잭션·유저 결제 집계
  · Item Lakehouse (S3 / Glue)   — 인게임 경제 로그·아이템 차원

데모에서는 하나의 SQLite를 쓰되, 커넥터가 "자기 소스 테이블만" 보도록 격리한다.
Meta Generate Agent가 각 소스 스키마를 읽어 메타데이터를 추출하고, OntoForge가 그 메타를
온톨로지(시맨틱 레이어)로 승격해 자연어→Cypher→SQL 질의를 가능하게 한다.

컬럼명·의미는 MEGS Studio가 공유한 테이블 명세서를 따르되, 데모 안정성을 위해 핵심만 추린다.
(source 값은 src/megs/sources.py 의 TABLE_SOURCE 와 일치한다.)
"""
from __future__ import annotations
import os
import random
import sqlite3
import datetime as dt

DB_PATH = os.environ.get("MEGS_DB", "./megs_source.db")

random.seed(42)

# ---- 테이블 스키마 (게임 DW 명세서 축약) --------------------------------
# 각 테이블: (테이블명, 한글명, 도메인구분, [(컬럼, 타입, 한글, 설명)])
SCHEMA: list[dict] = [
    {
        "table": "COMN_SALES_TXN", "korean": "공통매출내역", "layer": "Sales · Snowflake",
        "comment": "게임 공통 결제 트랜잭션 원장 (모든 게임 통합)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "매출 집계 기준일자"),
            ("GAME_ID", "TEXT", "게임아이디", "게임 구분 아이디 (STOVE_LORDNINE 등)"),
            ("PAYMT_TRANSAC_ID", "TEXT", "결제트랜잭션아이디", "결제 트랜잭션 단위 ID (PK)"),
            ("GUID", "TEXT", "GUID", "게임 내 유저를 식별하는 플랫폼 통합 ID"),
            ("STOVE_CHARACTER_ID", "TEXT", "스토브캐릭터아이디", "결제 당시 캐릭터 ID"),
            ("SERVER_CD", "TEXT", "서버코드", "결제가 발생한 게임 서버 코드"),
            ("COUNTRY_CD", "TEXT", "국가코드", "결제 발생 국가 (ISO 2자리)"),
            ("PAYMT_MARKET_CD", "TEXT", "결제마켓코드", "앱 마켓 (GOOGLE_PLAY/APPLE/ONE_STORE)"),
            ("PAYMT_METHOD_CD", "TEXT", "결제수단코드", "결제 수단 (CARD/POINT 등)"),
            ("PRODUCT_ID", "TEXT", "상품아이디", "구매 상품 ID"),
            ("PAYMT_AMT", "INTEGER", "결제금액", "실 결제 금액(원)"),
            ("PRODUCT_CNT", "INTEGER", "상품수", "구매 상품 수량"),
            ("PAYMT_DTM", "TEXT", "결제일시", "결제 발생 일시"),
            ("FREE_YN", "TEXT", "무료여부", "무료 재화 결제 여부(Y/N)"),
        ],
    },
    {
        "table": "COMN_SALES_USER_MST", "korean": "공통매출유저마스터", "layer": "Sales · Snowflake",
        "comment": "유저별 결제 집계 마스터 (누적/기간 결제·환불 요약)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("GAME_ID", "TEXT", "게임아이디", "게임 구분 아이디"),
            ("GUID", "TEXT", "GUID", "유저 식별 통합 ID"),
            ("FIRST_PAYMT_DT", "TEXT", "최초결제일자", "유저의 최초 결제 일자"),
            ("LAST_PAYMT_DT", "TEXT", "최종결제일자", "유저의 최종 결제 일자"),
            ("D30_ACM_PAYMT_AMT", "INTEGER", "30일누적결제금액", "최근 30일 누적 결제액"),
            ("ACM_PAYMT_AMT", "INTEGER", "누적결제금액", "전체 누적 결제액(LTV)"),
            ("ACM_PAYMT_CNT", "INTEGER", "누적결제수", "전체 누적 결제 횟수"),
            ("ACM_REFUND_AMT", "INTEGER", "누적환불금액", "전체 누적 환불액"),
        ],
    },
    {
        "table": "GAME_COMN_USER_MST", "korean": "공통유저마스터", "layer": "Game DW · RDB",
        "comment": "게임 유저 마스터 (계정 단위, 접속·유형·과금 요약)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "유저 정보 집계 기준일자"),
            ("GUID", "TEXT", "GUID", "유저 식별 통합 ID (PK)"),
            ("GAME_ID", "TEXT", "게임아이디", "소속 게임"),
            ("USER_TYPE_ITG_CD", "TEXT", "유저유형통합코드", "NRU/RETAIN/RETURN/CHURN"),
            ("FIRST_CONN_DTM", "TEXT", "최초접속일시", "게임 최초 접속 일시"),
            ("FIRST_CONN_COUNTRY_CD", "TEXT", "최초접속국가코드", "최초 접속 국가"),
            ("FIRST_CONN_OS_ITG_CD", "TEXT", "최초접속OS통합코드", "PC/IOS/AND"),
            ("LAST_CONN_DT", "TEXT", "최종접속일자", "최종 접속 일자"),
            ("LAST_CONN_SERVER_CD", "TEXT", "최종접속서버코드", "최종 접속 서버"),
            ("MAX_LEVEL", "INTEGER", "최대레벨", "보유 캐릭터 최대 레벨"),
            ("PU_FLAG", "INTEGER", "PU플래그", "과금 유저 여부(1/0)"),
            ("ACM_CONN_DCNT", "INTEGER", "누적접속일수", "누적 접속 일수"),
            ("ACM_PAYMT_AMT", "INTEGER", "누적결제금액", "누적 결제액"),
        ],
    },
    {
        "table": "GAME_COMN_CHARACTER_MST", "korean": "공통캐릭터마스터", "layer": "Game DW · RDB",
        "comment": "캐릭터 마스터 (1 유저 : N 캐릭터, 서버·레벨·전투력)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("CUID", "TEXT", "CUID", "캐릭터 고유 ID (PK)"),
            ("GUID", "TEXT", "GUID", "소유 유저 통합 ID (FK)"),
            ("SERVER_CD", "TEXT", "서버코드", "캐릭터 소속 서버"),
            ("CHARACTER_NM", "TEXT", "캐릭터명", "캐릭터 이름"),
            ("LEVEL", "INTEGER", "레벨", "캐릭터 레벨"),
            ("EXP", "INTEGER", "경험치", "누적 경험치"),
            ("REP_POWER_VAL_D", "INTEGER", "대표파워값", "전투력"),
            ("LAST_CONN_DT", "TEXT", "최종접속일자", "캐릭터 최종 접속일"),
            ("TDAY_PLAY_TIME", "INTEGER", "당일플레이시간", "당일 플레이 시간(분)"),
        ],
    },
    {
        "table": "GAME_COMN_DEVICE_MST", "korean": "공통디바이스마스터", "layer": "Game DW · RDB",
        "comment": "디바이스 마스터 (유저 접속 기기, 어뷰징 탐지 기반)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("DEVICE_ID", "TEXT", "디바이스아이디", "디바이스 고유 ID (PK)"),
            ("GUID", "TEXT", "GUID", "접속 유저 통합 ID (FK)"),
            ("FIRST_CONN_OS_ITG_CD", "TEXT", "최초접속OS통합코드", "PC/IOS/AND"),
            ("LAST_CONN_DT", "TEXT", "최종접속일자", "기기 최종 접속일"),
            ("ABNORMAL_SUSP_IP_YN", "TEXT", "비정상의심IP여부", "어뷰징 의심 여부(Y/N)"),
        ],
    },
    {
        "table": "GOODS_CHANGE_TXN", "korean": "재화변동내역", "layer": "Item Lakehouse · S3/Glue",
        "comment": "아이템/재화 획득·소비 로그 (인게임 경제)",
        "columns": [
            ("BASE_DT", "TEXT", "기준일자", "집계 기준일자"),
            ("GAME_ID", "TEXT", "게임아이디", "게임 구분"),
            ("CUID", "TEXT", "CUID", "캐릭터 ID (FK)"),
            ("ITEM_CD", "TEXT", "아이템코드", "아이템 고유 코드 (FK)"),
            ("CHANGE_DIV_CD", "TEXT", "변동구분코드", "GET(획득)/USE(소비)"),
            ("CHANGE_REASON_CD", "TEXT", "변동사유코드", "결제/퀘스트/상점/강화 등"),
            ("ITEM_CNT", "INTEGER", "아이템수량", "변동 수량"),
            ("CHANGE_DTM", "TEXT", "변동일시", "변동 발생 일시"),
        ],
    },
    {
        "table": "ITEM_DIM", "korean": "아이템차원", "layer": "Item Lakehouse · S3/Glue",
        "comment": "아이템 마스터 (아이템 메타 정보)",
        "columns": [
            ("ITEM_CD", "TEXT", "아이템코드", "아이템 고유 코드 (PK)"),
            ("ITEM_NM", "TEXT", "아이템명", "아이템 이름"),
            ("ITEM_CATEGORY_CD", "TEXT", "아이템카테고리코드", "AVATAR/WEAPON/CONSUM/CURRENCY"),
            ("GRADE_CD", "TEXT", "등급코드", "NORMAL/RARE/EPIC/LEGEND"),
            ("PRICE", "INTEGER", "가격", "캐시 상점 가격(원, 0=비판매)"),
        ],
    },
]

# ---- 코드 값 풀 ---------------------------------------------------------
GAMES = [
    ("STOVE_LORDNINE", "로드나인"),
    ("STOVE_LORDNINE_ASIA", "로드나인 아시아"),
    ("STOVE_CHAOSZERO", "카오스제로 나이트메어"),
    ("STOVE_BUBBLYZ", "버블리즈"),
]
COUNTRIES = ["KR", "JP", "US", "TW", "TH", "DE"]
OS = ["PC", "IOS", "AND"]
MARKETS = ["GOOGLE_PLAY", "APPLE", "ONE_STORE", "PC_MARKET"]
SERVERS = ["WORLD_LIVE_GLOBAL", "WORLD_LIVE_ASIA", "WORLD_LIVE_KR", "WORLD_LIVE_JP"]
USER_TYPES = ["NRU", "RETAIN", "RETURN", "CHURN"]
ITEM_CATS = ["AVATAR", "WEAPON", "CONSUM", "CURRENCY"]
GRADES = ["NORMAL", "RARE", "EPIC", "LEGEND"]
PAY_METHODS = ["CARD", "POINT", "GIFT"]

ITEMS = [
    ("IT0001", "전설의 검", "WEAPON", "LEGEND", 49000),
    ("IT0002", "화염 아바타 세트", "AVATAR", "EPIC", 29000),
    ("IT0003", "경험치 부스터", "CONSUM", "RARE", 3300),
    ("IT0004", "블루 다이아 100", "CURRENCY", "NORMAL", 12000),
    ("IT0005", "강화 주문서", "CONSUM", "RARE", 1500),
    ("IT0006", "레어 소환권", "CONSUM", "EPIC", 9900),
    ("IT0007", "프리미엄 패스", "CURRENCY", "EPIC", 19000),
    ("IT0008", "코스메틱 날개", "AVATAR", "LEGEND", 39000),
    ("IT0009", "부활의 깃털", "CONSUM", "NORMAL", 900),
    ("IT0010", "길드 깃발", "AVATAR", "RARE", 5500),
]

FIRST = ["Luuu", "Dark", "Neo", "Star", "Iron", "Moon", "Aqua", "Blaze", "Storm", "Zen"]
LAST = ["mia", "knight", "wolf", "sword", "hunter", "mage", "rider", "queen", "lord", "spark"]


def _rand_dt(days_back_max=180):
    d = dt.datetime(2026, 7, 5) - dt.timedelta(
        days=random.randint(0, days_back_max),
        hours=random.randint(0, 23), minutes=random.randint(0, 59))
    return d.strftime("%Y-%m-%d %H:%M:%S")


def _rand_date(days_back_max=180):
    d = dt.date(2026, 7, 5) - dt.timedelta(days=random.randint(0, days_back_max))
    return d.strftime("%Y-%m-%d")


def build(db_path: str = DB_PATH, n_users: int = 120) -> dict:
    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    cur = con.cursor()

    # DDL
    for t in SCHEMA:
        cols = ", ".join(f'"{c[0]}" {c[1]}' for c in t["columns"])
        cur.execute(f'CREATE TABLE "{t["table"]}" ({cols})')

    # 아이템 차원
    cur.executemany(
        'INSERT INTO ITEM_DIM VALUES (?,?,?,?,?)', ITEMS)

    base_dt = "2026-07-05"
    users, chars, devices = [], [], []
    sales, sales_mst, goods = [], [], []

    for i in range(n_users):
        guid = f"200{i:07d}"
        game_id, _ = random.choice(GAMES)
        utype = random.choices(USER_TYPES, weights=[15, 45, 20, 20])[0]
        country = random.choice(COUNTRIES)
        os_cd = random.choice(OS)
        server = random.choice(SERVERS)
        conn_days = random.randint(1, 300)
        is_pu = random.random() < 0.35
        max_level = random.randint(1, 120)
        first_conn = _rand_dt(300)
        last_conn_dt = _rand_date(30 if utype != "CHURN" else 120)

        # 유저별 결제
        acm_amt = 0
        n_pay = 0
        if is_pu:
            n_pay = random.randint(1, 25)
            for _ in range(n_pay):
                item = random.choice(ITEMS)
                amt = item[4] if item[4] > 0 else random.choice([1200, 3300, 9900])
                cnt = random.randint(1, 3)
                total = amt * cnt
                acm_amt += total
                sales.append((
                    base_dt, game_id, f"TX{random.randint(10**15,10**16-1)}",
                    guid, f"CH{random.randint(10**8,10**9)}", server, country,
                    random.choice(MARKETS), random.choice(PAY_METHODS),
                    item[0], amt, cnt, _rand_dt(90), "N"))
        first_pay = _rand_date(180) if is_pu else None
        last_pay = _rand_date(30) if is_pu else None
        d30 = int(acm_amt * random.uniform(0.05, 0.4)) if is_pu else 0
        sales_mst.append((
            base_dt, game_id, guid, first_pay, last_pay, d30, acm_amt,
            n_pay, int(acm_amt * random.uniform(0, 0.05))))

        users.append((
            base_dt, guid, game_id, utype, first_conn, country, os_cd,
            last_conn_dt, server, max_level, 1 if is_pu else 0, conn_days, acm_amt))

        # 캐릭터 1~3개
        for c in range(random.randint(1, 3)):
            cuid = f"CU{i:05d}{c}"
            lvl = random.randint(1, max_level)
            nm = random.choice(FIRST) + random.choice(LAST) + str(random.randint(1, 99))
            chars.append((
                base_dt, cuid, guid, server, nm, lvl, lvl * random.randint(800, 1500),
                lvl * random.randint(100, 900), last_conn_dt, random.randint(0, 480)))
            # 재화 변동 로그
            for _ in range(random.randint(0, 8)):
                item = random.choice(ITEMS)
                div = random.choice(["GET", "USE"])
                reason = random.choice(["PAYMENT", "QUEST", "SHOP", "ENHANCE", "REWARD"])
                goods.append((
                    base_dt, game_id, cuid, item[0], div, reason,
                    random.randint(1, 10), _rand_dt(60)))

        # 디바이스 1~2개
        for d in range(random.randint(1, 2)):
            devices.append((
                base_dt, f"DV{i:05d}{d}", guid, os_cd, last_conn_dt,
                "Y" if random.random() < 0.05 else "N"))

    cur.executemany(
        'INSERT INTO COMN_SALES_TXN VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', sales)
    cur.executemany(
        'INSERT INTO COMN_SALES_USER_MST VALUES (?,?,?,?,?,?,?,?,?)', sales_mst)
    cur.executemany(
        'INSERT INTO GAME_COMN_USER_MST VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', users)
    cur.executemany(
        'INSERT INTO GAME_COMN_CHARACTER_MST VALUES (?,?,?,?,?,?,?,?,?,?)', chars)
    cur.executemany(
        'INSERT INTO GAME_COMN_DEVICE_MST VALUES (?,?,?,?,?,?)', devices)
    cur.executemany(
        'INSERT INTO GOODS_CHANGE_TXN VALUES (?,?,?,?,?,?,?,?)', goods)

    con.commit()
    counts = {}
    for t in SCHEMA:
        counts[t["table"]] = cur.execute(
            f'SELECT COUNT(*) FROM "{t["table"]}"').fetchone()[0]
    con.close()
    return {"ok": True, "db_path": db_path, "counts": counts}


if __name__ == "__main__":
    import json
    print(json.dumps(build(), ensure_ascii=False, indent=2))
