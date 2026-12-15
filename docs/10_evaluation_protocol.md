# 10 평가 프로토콜

> 목적: π0.5 단독(A/B 중 하나)과 π0.5+residual의 정렬~삽입 성공률을 blind A/B로 비교하고, 전체 작업을 확인하는 절차와 기록 양식을 정한다.
> 논문 IV-B "Evaluation protocol"(장면 무작위, A/B 무작위 배정, 같은 초기 상태, 끝난 뒤 공개)을 따른다.

- 상태: 시작 자세 추출(`tools/sample_starts.py`), 배정 실행(`robot_run ab`), 영상과 집계를 모의 환경에서 확인했다(`python -m rby1_resfit.e2e 8`, `9`). 실로봇 평가 전이다
- 마지막 수정: 2026-12-15

## 1. 비교 대상

| 이름 | 실행 | 공통 조건 |
|---|---|---|
| base | 동기 실행기, residual 0(`base_only`) | 같은 π0.5 체크포인트, k=20 @30 Hz, 같은 안전 설정, 같은 시작 조건 목록 |
| residual | 동기 실행기, 최종 actor(탐색 noise 0) | 위와 같음 |

- 둘 다 동기 실행기로 돌린다. async 클라이언트를 쓰면 chunk 소비 방식이 달라서 비교가 공정하지 않다(ADR-002).

## 2. blind A/B 절차 (12/23)

1. **시작 조건 목록**: `docs/04` §3 분포에서 고정 시드로 N개를 뽑는다. 학습에 쓴 시드와 겹치지 않게 한다.
2. **배정**: 스크립트(`rby1_resfit/tools/ab_assign.py`)가 시작 조건마다 실행 순서(A 먼저 / B 먼저)와 A·B의 정체를 무작위로 정한다. 결과는 봉인 파일(`ab_key.json`)에 저장한다.
   - 배정 담당자는 판정자에게 `scores.csv`만 전달한다. 봉인 파일은 계정 소유자만 읽고 쓸 수 있으나 암호화되지는 않는다.
   - 실행기는 "A" 또는 "B"만 화면에 표시한다.
3. **실행**: 같은 시작 조건에서 A와 B를 연속으로 실행한다. 각각 리셋을 거친다.
4. **판정**: 운영자는 `1`/`0`+코드를 입력한다. 애매하면 영상 검수 대상으로 표시하고, 공개 전에 확정한다.
5. **공개**: 모든 시행이 끝나고 판정이 확정된 뒤에만 판정자에게 `ab_key.json`을 공개한다.

| 항목 | 값 |
|---|---|
| 시행 수 | 시작 조건 N = 30, 총 60회 [결정 필요] |
| 소요 | 회당 약 45 s(실행과 리셋) → 약 45분 + 휴식 |
| 중단 조건 | 안전 정지 3회 연속이면 중단하고 원인을 분석한다 |

## 3. 지표

| 지표 | 정의 |
|---|---|
| 성공률 | 성공 / (전체 − 무효 `x`). **Wilson 95% 신뢰구간**과 함께 보고한다 |
| 쌍대 비교 | 같은 시작 조건 쌍에서 (A 성공, B 실패)와 (A 실패, B 성공)의 수. McNemar 검정 [결정 필요] |
| 체결 시간 | 성공 에피소드의 정렬 시작~체결 스텝 수(중앙값, IQR) |
| 실패 유형 분포 | F2~F8 비율 |
| 안전 이벤트 | 유형별 횟수 / 시행 |
| residual 크기 | \|Δx\| 평균, 포화 비율(residual 쪽만). 공개 뒤 별도 실행 로그에서 확인한다 |

- 참고 수치: 논문 V-B에서 base 14% → 64%, 23% → 64%.

## 4. 전체 작업 확인 (12/24)

| 항목 | 내용 |
|---|---|
| 실행 | 동기 실행기, residual 포함. 정렬 시작 경계에서 자동 규칙으로 residual ON(`docs/04` §2-1) |
| 시작 | ready pose, 커넥터는 책상 표시 영역 안의 무작위 위치 |
| 시행 수 | 10 [결정 필요] |
| 비교 | 12/18 π0.5 단독 전체 작업 결과(async 클라이언트)와 단계별 도달률을 비교한다. 실행기가 다르므로 참고용이다 |
| 기록 | 단계별 성공(1~6), residual ON 시점 스텝, 실패 코드 |
| 영상 | front와 손 B 손목 영상, 성공 사례 대표 영상 1개 편집 |

## 5. 배정표 생성과 결과 집계

저장소 루트에서 아래 도구를 사용한다. 배정표와 집계 파일만 처리하며 로봇을 연결하거나 리셋하지 않는다.

### 5-1. 배정 담당자

```bash
python -m rby1_resfit.tools.ab_assign plan results/eval --pairs 30 --seed 1223 --full-trials 10
```

- 새 폴더에 `scores.csv`, `ab_key.json`, `full.csv`가 생긴다. 기존 폴더는 덮어쓰지 않는다.
- `--seed`는 시작 조건 추출을 재현하는 값이다. 같은 쌍의 두 행은 `start_id`와 `reset_seed`가 같다. 라벨별 정책과 A/B 실행 순서는 각각 별도의 난수 추첨으로 정한다. 재실행해도 배정은 달라지므로 키를 보존한다.
- 실제 실험에는 `tools/sample_starts.py`로 만든 평가용 시작 자세 목록과 포트 보정 파일을 `--catalogue eval_starts.json --calibration port.npz`로 지정한다. 실로봇 `robot_run ab`는 목록이 없으면 거부한다(ADR-044). 도구는 학습용 목록과 겹치는 자세를 쓰지 않는다. 생략한 예시는 리셋 시드와 ID만 만들며 실제 자세 분포는 확인하지 못한다.
- 시행은 `python -m rby1_resfit.executor.robot_run ab --plan results/eval ... --catalogue eval_starts.json --start-tolerance ...`로 실행한다(`docs/09` 명령 블록). 실행기는 판정자에게 A/B만 보여 주고, `scores.csv`의 `result`, `failure_code`, `steps`, `safety_events`, `front_video`, `left_video`, `note`를 시행 순서대로 채운다. note는 중립 문구(`operator x`, `system stop (see run log)`)만 쓴다. 재개할 때 기존 행이 실행 기록(cycle_log)과 다르거나 설정(`evaluation_setup.json`)이 바뀌었으면 거부한다.
- 실행 담당자는 봉인 파일의 `trial`과 `policy`를 사용하고 판정자에게는 A/B만 표시한다. 동일한 체크포인트, 안전 설정, 캘리브레이션 ID와 시작 자세를 별도 기록한다. CSV 자체로 물리적 시작 상태의 일치 여부를 검증할 수는 없다.

### 5-2. 판정자

`robot_run ab`가 채운 `scores.csv`를 영상으로 검수한다. 순서와 앞 여섯 열(`trial`부터 `label`까지)을 유지한다. 한 행에 한 번의 시도를 기록한다. 영상 ID와 메모에 실제 정책 이름이 노출되지 않도록 한다.

| 열 | 기록 방법 |
|---|---|
| `result` | 완전 체결은 `1`, 실패는 `0`, 무효는 `x`. 미판정은 빈칸으로 남기며 공개 전에 확정한다. |
| `failure_code` | 정렬·삽입 실패 시 F2~F8. 전체 작업에서는 F0~F8. 성공과 무효는 비운다. |
| `steps` | 유효한 시도의 양의 스텝 수. A/B는 정렬 시작부터, 전체 작업은 집기 시작부터 센다. |
| `safety_events` | 없으면 비우고 있으면 `torque\|stop`처럼 이벤트 이름을 세로줄로 구분한다. 같은 이름을 반복하면 각각 센다. |
| `front_video`, `left_video` | 유효한 시도의 전면·왼쪽 손목 영상 경로 또는 영상 ID. 영상 파일의 실제 존재와 내용은 판정자가 확인한다. |
| `note` | 무효 사유는 반드시 기록한다. 나머지 행에는 검수 메모를 남길 수 있다. |

### 5-3. 공개 후 집계

판정이 모두 확정된 뒤 배정 담당자가 실행한다.

```bash
python -m rby1_resfit.tools.ab_assign score results/eval
```

- 각 정책의 `n`은 그 정책의 유효 시행 수다. 성공률, Wilson 95% 신뢰구간, 성공 스텝 수의 중앙값·1사분위수·3사분위수·사분위 범위, 실패 유형별 건수와 전체 실패 중 비율을 JSON으로 출력한다.
- `paired`는 두 결과가 모두 유효한 쌍만 집계한다. `difference_percentage_points`는 100 × (residual만 성공한 쌍 수 − base만 성공한 쌍 수) / 유효한 쌍 수다. 한쪽만 무효면 그 쌍은 비교에서 제외하고 반대쪽의 유효 결과는 개별 정책 집계에 유지한다.
- 분모가 0인 성공률·쌍별 차이와 성공 기록이 없는 시간 요약은 `null`이다. 안전 이벤트는 무효까지 포함한 모든 시도에서 집계한다. McNemar 검정과 실행 로그의 보정량 분석은 별도 항목이다.

### 5-4. 전체 작업

`full.csv`는 정렬 구간 A/B와 독립적으로 작성한다. `trial`은 1부터 연속 번호로 유지한다. `policy`는 `base` 또는 `residual`, `executor`는 `sync` 또는 `async`로 기록한다. 유효한 행의 `pickup, head_grasp, handover, approach, align, insert`는 단계별 완료를 나타낸다. 집기·인계만 완료했다면 `1,1,1,0,0,0`을 입력한다. 마지막 단계는 최종 결과와 같아야 한다. 보정이 켜진 경우 `residual_on_step`에 0부터 센 첫 스텝을 기록한다. 게이트가 켜지지 않은 residual 시도는 빈칸으로 두고 그대로 집계한다. 한 `--run`의 `full` 기록은 코드, safety, residual 체크포인트가 하나여야 한다(섞이면 `export_full`이 거부한다).

동기 실행기의 전체 작업 실행(`robot_run full`)은 판정자의 단계 검토(`review.json`, 키는 영상 폴더 이름, 값의 `through`는 `none` 또는 마지막 완료 단계)와 합쳐 `full.csv`를 만든다. F0/F1 판정과 검토가 어긋나면 거부한다.

```bash
python -m rby1_resfit.executor.evaluation full --run <full_run> --annotations review.json --output full.csv
python -m rby1_resfit.tools.ab_assign full results/eval/full.csv
```

정책과 실행기 조합을 분리해 각 단계 완료 수를 전체 유효 시행 수로 나눈 `overall`과 직전 단계 완료 수로 나눈 `given_previous`를 출력한다. `insert.overall`은 전체 작업 성공률이고 `insert.given_previous`는 정렬 완료 후 조건부 체결률이다.
