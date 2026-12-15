# Pass 1 블라인드 검토 — 영역 H: 데이터 파이프라인

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 H다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### H. 데이터 파이프라인
- 녹화 래퍼 키 처리(a/1/0/e/r/q 등), 정렬 표시 없는 에피소드 처리.
- QA 제외 규칙, v3→v2.1 변환의 선택 목록 해시 대조.
- openpi config의 feature 이름·카메라 키·차원이 변환된 데이터셋과 일치하는가. norm stats 경로.

## 볼 곳

녹화 래퍼 키 처리와 옵션 검사(`data/record_with_stages.py`, `data/recording_keys.py`), sidecar(`data/stage_recorder.py`, `data/validate_samples.py`), QA(`data/qa_episodes.py`, 옛 지시문 처리 포함), 변환기(`third_party/lerobot_conversion/convert_v3_to_v2.py`)와 openpi 검증(`ref/openpi_connector_dataset.txt`, `ref/openpi_rby1_config.txt`)의 feature·카메라·차원 일치.

## 재현 테스트 아이디어 (GEMINI_CROSSVAL §5, 이 영역에 맞는 것만)

- residual 출력 0 → `q_cmd == a_base` (정확히 같음, 왼팔 외 차원 포함)
- 회전 플래그 off → 회전 성분 정확히 0
- 한계 위반 주입 → F8로 저장, 보상 0, 버퍼에 포함
- 시스템 결함 주입 → 무효, 버퍼에 미포함
- timeout 에피소드의 n-step target 값이 의도대로인지
- 체크포인트 저장 → 재개 → 같은 배치에서 같은 loss
- `safety.yaml` placeholder → 실행 거부
- 동기 실행기의 a_base와 사전계산 a_base가 같은 관측 열에서 일치

---

## 출력

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `H-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
