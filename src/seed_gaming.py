"""게임 도메인 워크샵 시연 시더 — 유저 페르소나 그래프.

게임사가 보유한 데이터(플레이 이력·구매 이력·커뮤니티 활동·데모그래픽)로
유저를 그래프화하고, 그 유저들을 묶은 '페르소나'를 정의한다.
이후 신규 서비스/마케팅/캐시아이템 같은 이벤트에 대해
"이 페르소나는 어떻게 답할까?"를 그래프 컨텍스트 기반으로 시뮬레이션한다.

실제 워크샵에서는 게임사의 운영 DB(로그/결제/CS·커뮤니티)에서
이 노드·엣지가 채워진다. 여기서는 데모용 시드.
"""
from ontology_workshop.graph import OntologyGraph, EntityType, RelationType


def seed_gaming(g: OntologyGraph):
    # --- T-Box: 엔티티 ---------------------------------------------------
    # 페르소나: 게임사가 정의하는 유저 아키타입(집계된 특성)
    g.add_entity_type(EntityType("Persona", {
        "name": "STRING",
        "summary": "STRING",
        "gender_skew": "STRING",     # 남성/여성/혼합
        "age_band": "STRING",        # 16-24 등
        "spend_tier": "STRING",      # 무과금/라이트/미들/헤비
        "motivation": "STRING",      # 경쟁·수집·소셜·실력 등 핵심 동기
        "price_sensitivity": "STRING",  # 매우낮음~매우높음
    }, primary_key="name"))

    # 게이머: 데모그래픽 + 행동 요약
    g.add_entity_type(EntityType("Gamer", {
        "id": "STRING",
        "nickname": "STRING",
        "gender": "STRING",
        "age": "INT64",
        "region": "STRING",
        "spend_tier": "STRING",
        "lifetime_spend": "INT64",   # 누적 결제액(원)
    }, primary_key="id"))

    # 게임: 플레이 이력 대상
    g.add_entity_type(EntityType("Game", {
        "title": "STRING",
        "genre": "STRING",
        "platform": "STRING",
        "monetization": "STRING",    # 확률형/패스/코스메틱/B2P 등
    }, primary_key="title"))

    # 캐시아이템: 구매 이력 대상(과거 상품 카탈로그)
    g.add_entity_type(EntityType("CashItem", {
        "id": "STRING",
        "name": "STRING",
        "type": "STRING",            # 강화/확률형/코스메틱/패스/편의
        "price": "INT64",
    }, primary_key="id"))

    # 커뮤니티 활동: 게시/댓글/투표 등 + 감성
    g.add_entity_type(EntityType("CommunityActivity", {
        "id": "STRING",
        "topic": "STRING",
        "channel": "STRING",         # 공식포럼/디스코드/리뷰 등
        "sentiment": "STRING",       # 긍정/중립/부정
    }, primary_key="id"))

    # --- T-Box: 관계 -----------------------------------------------------
    g.add_relation_type(RelationType("BELONGS_TO_PERSONA", "Gamer", "Persona",
                                     "N:1"))
    g.add_relation_type(RelationType("PLAYS", "Gamer", "Game", "N:M",
                                     {"hours": "INT64", "last_played": "STRING"}))
    g.add_relation_type(RelationType("PURCHASED", "Gamer", "CashItem", "N:M",
                                     {"price": "INT64", "date": "STRING"}))
    g.add_relation_type(RelationType("POSTED", "Gamer", "CommunityActivity",
                                     "1:N"))

    # --- A-Box: 페르소나 -------------------------------------------------
    g.add_instance("Persona", {
        "name": "경쟁형 헤비과금러",
        "summary": "랭킹·승률에 민감하고 우위를 위해 지갑을 여는 코어 유저",
        "gender_skew": "남성", "age_band": "25-34", "spend_tier": "헤비",
        "motivation": "경쟁우위", "price_sensitivity": "매우낮음"})
    g.add_instance("Persona", {
        "name": "코스메틱 콜렉터",
        "summary": "성능보다 외형·수집·자기표현에 지출하는 소셜 유저",
        "gender_skew": "여성", "age_band": "19-29", "spend_tier": "미들",
        "motivation": "수집·자기표현", "price_sensitivity": "중간"})
    g.add_instance("Persona", {
        "name": "무과금 코어게이머",
        "summary": "실력·공정성을 중시하며 P2W에 민감하게 반응하는 여론 주도층",
        "gender_skew": "남성", "age_band": "16-24", "spend_tier": "무과금",
        "motivation": "실력·공정성", "price_sensitivity": "매우높음"})

    # --- A-Box: 게임 -----------------------------------------------------
    g.add_instance("Game", {"title": "발할라 라이즈", "genre": "MMORPG",
                            "platform": "PC", "monetization": "확률형"})
    g.add_instance("Game", {"title": "네온 스트라이크", "genre": "FPS",
                            "platform": "PC", "monetization": "코스메틱"})
    g.add_instance("Game", {"title": "스타시드", "genre": "수집형RPG",
                            "platform": "모바일", "monetization": "확률형"})
    g.add_instance("Game", {"title": "택틱스 아레나", "genre": "전략",
                            "platform": "PC", "monetization": "패스"})

    # --- A-Box: 캐시아이템(과거 상품) -----------------------------------
    g.add_instance("CashItem", {"id": "ci_enh", "name": "전설 강화 주문서",
                                "type": "강화", "price": 33000})
    g.add_instance("CashItem", {"id": "ci_gacha", "name": "한정 캐릭터 뽑기 10연",
                                "type": "확률형", "price": 29000})
    g.add_instance("CashItem", {"id": "ci_skin", "name": "시즌 한정 스킨",
                                "type": "코스메틱", "price": 19000})
    g.add_instance("CashItem", {"id": "ci_emote", "name": "감정표현 번들",
                                "type": "코스메틱", "price": 9900})
    g.add_instance("CashItem", {"id": "ci_pass", "name": "시즌 배틀패스",
                                "type": "패스", "price": 16500})

    # --- A-Box: 게이머 + 행동 -------------------------------------------
    # 헤비과금러 대표
    g.add_instance("Gamer", {"id": "g1", "nickname": "RagnarPK", "gender": "남성",
                             "age": 31, "region": "서울", "spend_tier": "헤비",
                             "lifetime_spend": 4200000})
    g.add_instance("Gamer", {"id": "g2", "nickname": "황실기사", "gender": "남성",
                             "age": 28, "region": "경기", "spend_tier": "헤비",
                             "lifetime_spend": 2800000})
    # 코스메틱 콜렉터 대표
    g.add_instance("Gamer", {"id": "g3", "nickname": "별빛수집가", "gender": "여성",
                             "age": 24, "region": "부산", "spend_tier": "미들",
                             "lifetime_spend": 760000})
    g.add_instance("Gamer", {"id": "g4", "nickname": "핑크네온", "gender": "여성",
                             "age": 26, "region": "서울", "spend_tier": "미들",
                             "lifetime_spend": 540000})
    # 무과금 코어 대표
    g.add_instance("Gamer", {"id": "g5", "nickname": "노페이장인", "gender": "남성",
                             "age": 19, "region": "대구", "spend_tier": "무과금",
                             "lifetime_spend": 0})
    g.add_instance("Gamer", {"id": "g6", "nickname": "실력파", "gender": "남성",
                             "age": 22, "region": "인천", "spend_tier": "무과금",
                             "lifetime_spend": 0})

    # 페르소나 소속
    for gid in ("g1", "g2"):
        g.add_edge("BELONGS_TO_PERSONA", gid, "경쟁형 헤비과금러")
    for gid in ("g3", "g4"):
        g.add_edge("BELONGS_TO_PERSONA", gid, "코스메틱 콜렉터")
    for gid in ("g5", "g6"):
        g.add_edge("BELONGS_TO_PERSONA", gid, "무과금 코어게이머")

    # 플레이 이력
    g.add_edge("PLAYS", "g1", "발할라 라이즈", {"hours": 1900, "last_played": "2026-05-30"})
    g.add_edge("PLAYS", "g1", "스타시드", {"hours": 420, "last_played": "2026-05-28"})
    g.add_edge("PLAYS", "g2", "발할라 라이즈", {"hours": 1500, "last_played": "2026-05-31"})
    g.add_edge("PLAYS", "g3", "네온 스트라이크", {"hours": 600, "last_played": "2026-05-29"})
    g.add_edge("PLAYS", "g3", "스타시드", {"hours": 800, "last_played": "2026-05-31"})
    g.add_edge("PLAYS", "g4", "네온 스트라이크", {"hours": 540, "last_played": "2026-05-30"})
    g.add_edge("PLAYS", "g5", "택틱스 아레나", {"hours": 1200, "last_played": "2026-05-31"})
    g.add_edge("PLAYS", "g5", "네온 스트라이크", {"hours": 700, "last_played": "2026-05-31"})
    g.add_edge("PLAYS", "g6", "택틱스 아레나", {"hours": 980, "last_played": "2026-05-30"})

    # 구매 이력
    g.add_edge("PURCHASED", "g1", "ci_enh", {"price": 33000, "date": "2026-05-10"})
    g.add_edge("PURCHASED", "g1", "ci_gacha", {"price": 29000, "date": "2026-05-20"})
    g.add_edge("PURCHASED", "g2", "ci_enh", {"price": 33000, "date": "2026-04-28"})
    g.add_edge("PURCHASED", "g2", "ci_gacha", {"price": 29000, "date": "2026-05-18"})
    g.add_edge("PURCHASED", "g3", "ci_skin", {"price": 19000, "date": "2026-05-22"})
    g.add_edge("PURCHASED", "g3", "ci_emote", {"price": 9900, "date": "2026-05-23"})
    g.add_edge("PURCHASED", "g4", "ci_skin", {"price": 19000, "date": "2026-05-15"})
    g.add_edge("PURCHASED", "g4", "ci_pass", {"price": 16500, "date": "2026-05-01"})
    # g5, g6: 무과금 — 구매 없음

    # 커뮤니티 활동
    g.add_instance("CommunityActivity", {"id": "c1", "topic": "신규 강화 확률 공개 요구",
                                         "channel": "공식포럼", "sentiment": "중립"})
    g.add_instance("CommunityActivity", {"id": "c2", "topic": "랭킹전 밸런스 칭찬",
                                         "channel": "디스코드", "sentiment": "긍정"})
    g.add_instance("CommunityActivity", {"id": "c3", "topic": "신규 스킨 디자인 호평",
                                         "channel": "공식포럼", "sentiment": "긍정"})
    g.add_instance("CommunityActivity", {"id": "c4", "topic": "콜라보 코스메틱 요청",
                                         "channel": "디스코드", "sentiment": "긍정"})
    g.add_instance("CommunityActivity", {"id": "c5", "topic": "확률형 강화 P2W 비판",
                                         "channel": "공식포럼", "sentiment": "부정"})
    g.add_instance("CommunityActivity", {"id": "c6", "topic": "무과금 성장 곡선 불만",
                                         "channel": "리뷰", "sentiment": "부정"})

    g.add_edge("POSTED", "g1", "c1")
    g.add_edge("POSTED", "g2", "c2")
    g.add_edge("POSTED", "g3", "c3")
    g.add_edge("POSTED", "g4", "c4")
    g.add_edge("POSTED", "g5", "c5")
    g.add_edge("POSTED", "g6", "c6")


if __name__ == "__main__":
    g = OntologyGraph("./workshop.kuzu", fresh=True)
    seed_gaming(g)
    print("=== 게이밍 페르소나 시드 완료 ===")
    snap = g.snapshot()
    print(f"노드 {len(snap['nodes'])} · 엣지 {len(snap['edges'])}")
    r = g.query(
        "MATCH (p:Persona)<-[:BELONGS_TO_PERSONA]-(gm:Gamer) "
        "RETURN p.name, count(gm) AS gamers, avg(gm.lifetime_spend) AS avg_spend "
        "ORDER BY avg_spend DESC")
    for row in r.get("rows", []):
        print(row)
