# Pass 1 블라인드 검토 — 영역 I: 평가

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 I다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### I. 평가
- A/B 블라인드 배정과 시드 재현성.
- base_only와 eval이 **residual 유무만 다르고 나머지 실행 경로가 같은가**(그렇지 않으면 비교가 무의미).
- 실시간 전체 작업(live evaluation)에서 게이트 전후 전환이 학습 때 조건과 같은가.

## 볼 곳

blind 배정(`tools/ab_assign.py`), 실행 결과 기록(`executor/evaluation.py`의 `BlindSchedule`, `export_full`), `executor/robot_run.py`의 `stage_ab`·`stage_eval`·`full`과 base_only가 residual 유무만 다른지, 시작 자세 목록(`tools/sample_starts.py`), 영상 증거(`tools/episode_logger.py`).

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

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `I-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
