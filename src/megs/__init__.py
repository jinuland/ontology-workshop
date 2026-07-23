"""MEGS Studio 연합 질의 시맨틱 레이어.

- sources    : 소스 레지스트리 + 엔티티→소스 매핑 + 조인 정책 매트릭스
- connectors : SourceConnector 인터페이스 + Mock/실소스 어댑터
- planner    : QuerySpec 컴파일 → 소스분할 → 전략판정 → dialect SQL → 실행·병합

설계: docs/megs/FEDERATED_SEMANTIC_LAYER.md
"""
