# 06 π0.5 파인튜닝과 단독 평가

> 목적: π0.5 config, norm stats, 학습, 서빙, 단독 평가 절차를 정하고, 12/18 RL 진행 여부(Go/No-go) 기준을 정한다.
> 학습 전 `docs/05` §6의 실제 성공 시연 검수와 v2.1 변환을 마친다. 파일럿은 `docs/05` §8의 전용 설정을 쓴다.

- 상태: 초안
- 마지막 수정: 2026-12-14

## 1. 커넥터 학습 설정

| 이름 | 내용 | 근거 |
|---|---|---|
| `pi05_rby1_connector` | `pi05_rby1_sample` 복제. 전체 FT, `action_horizon=40`, `repo_id="local/rby1_connector_insertion_v21"`, delta 관절 + absolute 그리퍼 | `rby1-openpi/src/openpi/training/config.py` |
| `pi05_rby1_connector_lora` | 같은 데이터. `gemma_2b_lora` + `gemma_300m_lora`, `get_freeze_filter()`, `ema_decay=None` | `config.py` |

- **전체 FT와 LoRA 중 무엇을 쓸지는 [결정 필요]**: GPU서버 VRAM에 따른다. upstream 기준은 전체 FT > 70 GB, LoRA > 22.5 GB다(`docs/02` §2-4).
- pi05와 LoRA를 함께 쓴 예시는 레포에 없다 [추정: 동작함]. 학습을 시작할 때 초기화와 첫 step이 성공하는지 확인한다.
- 학습 스텝·스케줄은 sample의 값(50k, warmup 10k)이다. 체크포인트는 5k마다 저장된다. 12/18 평가는 그 시점의 최신 체크포인트로 한다.
- 파일럿은 `pi05_rby1_connector_pilot`과 `pi05_rby1_connector_pilot_lora`만 사용한다. 두 설정은 `local/rby1_connector_pilot_v21`에 연결된다.

## 2. 정규화와 본 학습

공식 흐름(`rby1-openpi/README.md:59-125`)과 같다: v3 수집본 → v2.1 변환 → `compute_norm_stats.py` → `train.py`. HF에 올린 녹화는 `hf download <ID> --repo-type dataset --local-dir <폴더>`로 받아 `docs/05` §6의 병합·검수·변환을 거친다. GPU 서버에 동기화한 OpenPI 환경에서 실행한다. 이 저장소의 `uv.lock`은 LeRobot `0cf8648`과 `datasets 3.6.0`을 사용한다. 녹화용 LeRobot 0.6.2와 `datasets 4.x`는 별도 환경에서 사용한다. `HF_LEROBOT_HOME`은 `docs/05` §6에서 변환한 `local/` 폴더의 상위 경로다. 아래 명령은 전체 FT용이다. LoRA는 `cfg=pi05_rby1_connector_lora`로 바꾼다.

```bash
set -e
cd ~/rb/rby1-openpi
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
cfg=pi05_rby1_connector
GIT_LFS_SKIP_SMUDGE=1 uv sync
uv run scripts/compute_norm_stats.py --config-name "$cfg"
WANDB_MODE=disabled uv run scripts/train.py "$cfg" --exp-name=connector_v1
```

- 정규화와 학습 때 `connector_dataset.py`가 검수 목록을 읽고 성공 판정, 연속 번호, Parquet 해시, 카메라 3대의 영상 유무, 전체 프레임 수를 대조한다. `local/rby1_connector_insertion_v21/meta/resfit_selection.json`과 로그에 표시된 채택 수를 확인한다.
- 정규화는 마지막 불완전 배치까지 모든 승인 프레임을 사용한다. 통계와 목록 해시는 `assets/$cfg/local/rby1_connector_insertion_v21/{norm_stats.json,resfit_selection.sha256}`에 저장된다. 관절은 상대 행동, 그리퍼는 절대 행동 기준이다. 학습할 때 목록 해시가 다르면 중단한다.
- 기존 통계와 실험 폴더를 덮어쓰지 않는다. 같은 데이터와 설정으로 다른 실험을 수행할 때는 정규화 명령을 생략하고 새 `--exp-name`으로 학습한다. 중단된 동일 실험을 이어가려면 원래 이름에 `--resume`을 추가한다.
- 검수 결과가 바뀌면 새 상위 경로에 다시 변환한다. 기존 통계와 체크포인트를 보존하려면 새 작업 폴더에서 `uv run --project "$HOME/rb/rby1-openpi" "$HOME/rb/rby1-openpi/scripts/compute_norm_stats.py" --config-name "$cfg"` 형식으로 정규화하고 같은 위치에서 `train.py`도 같은 방식으로 실행한다. 기본 `assets/`와 `checkpoints/`는 실행 위치 기준이다.

## 3. 서빙

**[옆PC]** `cd ~/rb/rby1-openpi`에서 `cfg`를 실제 훈련 설정 이름, `ckpt_dir`을 체크포인트 폴더, `server_ip`를 신뢰할 수 있는 로봇 전용 사설망의 서버 주소로 설정한다. 같은 장비에서만 쓸 때는 `127.0.0.1`을 사용한다.
```bash
uv run src/openpi/serving/zmq_policy_server.py --config-name "$cfg" --checkpoint-dir "$ckpt_dir" --host "$server_ip" --port 5555
```
- 근거: `rby1-openpi/README.md:160-164`
- `--config-name`은 반드시 넘긴다. 기본값 `pi05_rby1`은 등록되어 있지 않다(`zmq_policy_server.py:57`).
- 체크포인트는 GPU서버에서 `<ckpt_dir>`로 복사한다. norm stats가 체크포인트의 `assets/`에 함께 들어 있는지 확인한다.
- 로봇 연결 없이 서버 응답만 확인하려면 `~/rb`에서 `python -c 'import sys; from rby1_resfit.executor.pi05_client import Pi05; Pi05(sys.argv[1]).ping()' "$server_ip"`를 실행한다. 서버가 출력하는 `Checkpoint id`를 시연 버퍼 생성에 전달한다. 동기 클라이언트는 최초 연결과 매 요청에서 이 이름을 대조한다. 같은 이름 아래의 가중치 변경은 탐지할 수 없으므로 실험마다 새 이름을 쓴다.

## 4. 단독 실행 (두 가지 경로)

**A. 전체 작업(집기~체결), π0.5 단독: 공식 async 클라이언트.** [UPC] `cd ~/rb/rby1-lerobot`. 로봇이 움직이므로 사용자가 실행한다.
```bash
lerobot-robot-client --backend=pi05_zmq --robot.type=rby1 --robot.address=192.168.30.1:50051 \
  --robot.cameras='<녹화와 동일>' --server_address=<옆PC_IP>:5555 \
  --task="$(python -c 'import yaml; print(yaml.safe_load(open("../rby1_resfit/configs/robot.yaml"))["task_prompt"])')" \
  --actions_per_chunk=40 --chunk_size_threshold=0.5 --aggregate_fn_name=weighted_average
```
- 근거: `rby1-openpi/README.md:187-190`, `LRA/robot_client.py:50-58`, `LRA/configs.py:119,133,136`
- `--task`는 학습 데이터의 지시문(`robot.yaml`의 `task_prompt`, ADR-050)과 글자까지 같아야 한다. 변환기가 모든 에피소드를 이 문장으로 통일하므로 옛 지시문을 쓰면 학습 분포 밖 입력이 된다.
- `--actions_per_chunk`는 ZMQ에서 쓰이지 않지만 필수 인자다.

**B. 정렬 시작 조건에서 π0.5 단독 실행.** `rby1_resfit.executor.episode_runner.collect`의 `mode="base_only"`가 A/B 기준선이다. 실험군은 `mode="eval"`을 쓴다. 두 조건 모두 정렬 시작 시 청크를 초기화하고 40개 예측 중 앞 20개를 같은 순서와 주기로 사용한다. A의 비동기 전체 평가와 분리해 집계한다. 실장비 연결 전에는 환경 어댑터, 비상 정지, 실측 제한값과 포트 좌표계를 별도로 검증한다.

## 5. 단독 평가 프로토콜 (12/18)

| 평가 | 시행 수 | 시작 | 실행기 |
|---|---|---|---|
| 전체 작업 | 10 [결정 필요] | ready pose, 커넥터는 표시 영역 안 무작위 | async 클라이언트 |
| 정렬~삽입 | 20 [결정 필요] | 정렬 시작 조건 샘플(고정 시드 목록) | 동기 실행기, residual 0 |

기록표는 시행마다 한 줄씩 `results/base_eval_1218.csv`에 쓴다.

| trial | 평가 | 시작 id | 단계1 | 단계2 | 단계3 | 정렬 | 삽입 | 결과 | 실패 코드 | 소요 s | 메모 |
|---|---|---|---|---|---|---|---|---|---|---|---|

- 단계 칸에는 성공 ✓, 실패 ✗, 미도달 –를 적는다. 실패 코드는 `docs/04` §5를 쓴다.
- 영상은 front와 손 B 손목 카메라를 모두 저장한다.

## 6. Go/No-go (12/18 저녁)

| 정렬~삽입 base 성공률 | 판정 | 조치 |
|---|---|---|
| 약 20~60% | **Go** | 12/21 RL 1차 |
| 0~10% | No-go(RL 효과 없음, 논문 VI) | 다음 중 하나를 고른다. ① 정렬 전용 시연을 보강하고(+20~40) 재학습한다. ② 정렬 시작 조건을 완화한다(포트에 더 가까이, 오프셋 축소). 12/21 오전에 다시 평가한다 |
| 70% 이상 | Go(조건 조정) | 시작 조건 분포를 넓혀서(오프셋 확대, 지그 표시 위치 추가) 성공률을 40~60%로 맞춘 뒤 RL |
| 10~20% | 조건부 Go | 시작 조건을 약간 완화하고 Go |

- 실패 유형을 보고 판단한다.
  - F3(입구 걸림)와 F5(부분 체결) 위주라면 residual이 고칠 수 있는 정밀도 문제다. → Go 쪽으로 판단한다.
  - F2(낙하)와 F4(정렬 이탈) 위주라면 base 문제다. → 시연 보강 쪽으로 판단한다.
