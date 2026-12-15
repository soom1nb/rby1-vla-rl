# Pass 1 블라인드 검토 — 영역 C1: ResFiT 학습 정확성 1: 알고리즘·수치

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 C1다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### C. ResFiT 학습 정확성
- 버퍼 튜플 `(s, a_b, a, s', a_b', r, d)`가 실제로 그 스텝에 실행된 값인가.
- n-step return이 에피소드 끝, timeout, F8, 무효 처리에서 올바르게 끊기는가. **timeout을 terminal(d=1)로 보는지 bootstrap하는지**가 의도·문서와 일치하는가.
- target policy smoothing 노이즈와 클립이 residual 공간에서 적용되는가.
- REDQ: target은 무작위 부분집합 min, actor 업데이트는 전체 앙상블 평균인가.
- LayerNorm 위치, delayed actor 주기, Polyak τ, UTD 계산(새 스텝 수 × UTD)이 맞는가.
- 오프라인:온라인 50:50 샘플링이 온라인 데이터가 아주 적을 때 어떻게 동작하는가.
- 정규화 통계(자세 오차 z-score 등)가 체크포인트와 함께 저장되고, eval·실행·재개 시 **같은 값**을 쓰는가.
- warmup·critic 사전학습 카운터가 재개 후에도 이어지는가. 재개 시 optimizer, target network, RNG 상태가 복원되는가.
- 수치(γ, n, UTD, 앙상블 크기, 부분집합 크기, actor lr, 노이즈)를 논문 III-C와 공식 코드 기본값과 대조하라. 다르면 이유가 문서에 있는가.

## 볼 곳

`rl/learner.py`의 critic/actor 업데이트, target, REDQ 부분집합, LayerNorm, smoothing, Polyak, delayed actor, 정규화 통계. 공식 `ref/resfit_q_agent.txt`, `ref/resfit_residual_td3_config.txt`, 논문 발췌와 수치·식을 대조한다. 체크리스트 C 중 n-step·재개·버퍼 항목은 C2에서 본다.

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

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `C1-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
