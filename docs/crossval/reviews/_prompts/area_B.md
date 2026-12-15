# Pass 1 블라인드 검토 — 영역 B: Residual 합성

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 B다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### B. Residual 합성
- 실행, actor 학습, target 계산이 **같은 합성 함수**를 쓰는가(복사본이 따로 있지 않은가).
- J⁺를 어느 q에서 계산하는가(q_base vs 현재 q). damping 값, 특이점 근처 거동.
- 포트 좌표계 회전 R의 방향(포트→베이스인지 베이스→포트인지)이 맞는가.
- 클립이 합성 전/후 어디에 있고, 안전 모듈 클립과 이중으로 걸리며 학습 신호를 왜곡하지 않는가.
- 오른팔·그리퍼·토르소·헤드에 residual이 새어 들어가는 경로가 없는가.

## 볼 곳

`rl/learner.py`의 `_compose`·`compose_action`, `executor/kinematics.py`의 자코비안·포트 좌표계, `executor/episode_runner.py`에서 합성과 안전 검사의 순서, `safety/checks.py` 클립. 공식 코드의 residual 합성(`ref/resfit_residual_env_wrapper.txt`)과 논문 발췌를 대조한다.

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

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `B-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
