---
reviewer: gemini (gemini-4-neon-high, agy)
type: recheck
tag: pass5
date: 20261215
inputs: [docs/crossval/reviews/_prompts/recheck3_verify.log rby1_resfit/tests/crossval_gemini/test_recheck2_refutations.py rby1_resfit/tests/crossval_gemini/test_offline_tools.py rby1_resfit/safety/config.py rby1_resfit/executor/rby1_env.py rby1_resfit/safety/checks.py rby1_resfit/safety/watchdog.py]
---

## §1 결론

S-01, S-02, S-03 세 건은 Claude의 "결함 아님" 판정에 **동의**한다(`load_safety`의 `SECTIONS` 분리, `Rby1Env.disarm`의 선행 `None` 대입, `check_reset`의 `np.minimum(limits.step, step)` 전달이 첨부 코드에서 그대로 확인된다). 다만 S-03 근거 테스트는 `_joints`를 mock해 인자 전달만 확인하므로 실제 `Rejected("step")` 거부는 검사하지 않는다. S-05는 **부분 동의**한다: `cancel_control()`이 정상 호출·성공하여 송신이 실패하는 경로에서는 `status`가 먼저 `-1`/`2`/`-2`로 기록되므로 Claude의 순서 설명은 맞지만, `status`를 먼저 `-1`/`2`로 둔 뒤 `finally`의 `robot.cancel_control()`이 예외를 던지면 `status = -3` 갱신이 건너뛰어져 `Watchdog.require()`가 미확인 정지를 `SystemFault`가 아닌 `Rejected`(F8)로 오분류하는 결함(`T-01`, P1)이 남아 있다.

## §2 판정 표

| ID | 판정 | 근거(file:line) | 근거 테스트가 성질을 검사하는가 | 비고 |
|---|---|---|---|---|
| S-01 | 동의 | `rby1_resfit/safety/config.py:34`, `170-172`, `244-253` (`SECTIONS`에 `full_task` 미포함, `raw.get("full_task")`에 `None`이 하나라도 있으면 `full_task = None`) | **예**. `rby1_resfit/tests/crossval_gemini/test_recheck2_refutations.py:21-25`와 `rby1_resfit/tests/crossval_gemini/test_offline_tools.py:146-154`가 실제 `load_safety()`를 mock 없이 호출해 `full_task` 부재·전체 null·단일 키 null·정상값·`max_steps=0` 거부를 모두 검증한다. | 헬퍼 `write_safety` 및 레포 `configs/safety.yaml` 본문은 미첨부(`[미확인]`). 리스트 내부에 `null`이 들어 있거나 키 일부만 있는 부분 딕셔너리는 `None`이 아니라 `ValueError`/`KeyError`로 거부된다(안전 측 실패). |
| S-02 | 동의 | `rby1_resfit/executor/rby1_env.py:157-160` (`dog, self.watchdog = self.watchdog, None` 이후 `dog.close()` 호출) | **예**. `rby1_resfit/tests/crossval_gemini/test_recheck2_refutations.py:28-38`이 실제 `Rby1Env.disarm()`에 `close()`가 `SystemFault`를 던지는 stub을 넣어 예외 전파와 `env.watchdog is None`을 직접 검증한다. | `arm()` 실패 경로(`rby1_resfit/executor/rby1_env.py:146-155`)도 `dog.arm()` 성공 후에만 `self.watchdog = dog`를 대입하므로 stale 참조가 남지 않는다. |
| S-03 | 동의 | `rby1_resfit/safety/checks.py:72-73`, `84-91`(`check_reset`이 `np.minimum(limits.step, step)`을 `_joints`에 전달), `rby1_resfit/executor/rby1_env.py:270-276`, `320` | **부분적**. `rby1_resfit/tests/crossval_gemini/test_recheck2_refutations.py:41-46`은 `checks._joints`를 `patch.object`로 mock하고 `model/obs/previous/proposed`에 `None`을 넣어 마지막 인자(`np.minimum` 결과)만 확인한다. `_joints`가 실제 `Rejected("step")`을 발생시키는 종단 거부는 검사하지 않는다(코드 정적 확인으로 실제 거부는 뒷받침됨). | `rby1_resfit/safety/config.py:232-233`은 `reset.teleop_step_rad > limits.step_rad` 설정을 경고 없이 허용하고 런타임에 `limits.step`으로 잘라낸다(안전 측 동작이나 의도와 다를 수 있음). |
| S-05 | 부분 동의 | `rby1_resfit/safety/watchdog.py:25-53`, `64`(`ctx.Value`), `92-99`; `rby1_resfit/executor/rby1_env.py:183-188` | **부분적**. `rby1_resfit/tests/crossval_gemini/test_recheck2_refutations.py:49-77`은 단일 프로세스에서 `SimpleNamespace`/`threading.Event`로 `_monitor`를 호출해 `-1`(과부하)·`2`(중단) 두 경로의 `cancel_control()` 진입 시 `status.value`만 확인한다. `-2` 경로(heartbeat 만료·`try` 예외), 프로세스 간 `mp.Value` + `rby1_env._send()` → `require()` 연쇄(`test_send_failed_by_a_watchdog_stop_is_f8`는 미첨부 `[미확인]`), `cancel_control()` 실패/예외 경로는 검사하지 않는다. | `cancel_control()`이 정상 성공해 송신이 실패하는 경우 `status` 선갱신은 성립한다. 그러나 `cancel_control()`이 예외를 던지면 `status = -3`이 실행되지 않아 `require()`가 미확인 정지를 `Rejected`로 오분류한다(§3 `T-01`). 또한 `cancel_control()` 실행 중(`False` 반환 전) 다른 사유로 `require()`가 호출되면 `-3` 기록 전에 `-1`/`2`를 보고 `Rejected`를 먼저 던질 수 있다. |

## §3 새 P0/P1

| ID | 심각도 | 위치 | 문제 | 근거 | 확인 수준 |
|---|---|---|---|---|---|
| T-01 | P1 | `rby1_resfit/safety/watchdog.py:48-53`, `rby1_resfit/safety/watchdog.py:92-99` | `_monitor`의 `finally`에서 `robot.cancel_control()`이 `False`를 반환하는 대신 예외(예: gRPC/SDK 통신 오류)를 던지면 `status.value = -3` 대입이 건너뛰어져 `status.value`가 `-1`(과부하) 또는 `2`(운영자 정지)로 남는다. 이후 `Watchdog.require()`는 `status.value < -1`(`94`)이 거짓이고 `status.value in (-1, 2)`(`96`)가 참이므로, 자식 프로세스가 비정상 종료(`exitcode != 0`)했더라도 `SystemFault("Watchdog failed or its stop was not confirmed")` 대신 확인된 정지(`Rejected`)를 발생시킨다. 특히 `rby1_resfit/executor/rby1_env.py:183-188`에서 로봇 연결 끊김 등으로 `send_action()`의 `SystemFault`와 `cancel_control()` 예외가 함께 일어나면, 미확인 정지/시스템 결함이 `Rejected`(F8, 보상 0)로 오분류된다. (`Watchdog.close()`의 `exitcode != 0` 검사(`122-123`)가 호출되는 시점과 에피소드 기록 순서는 호출부 미첨부로 `[미확인]`.) | `watchdog.py:52-53`: `if not robot.cancel_control(): status.value = -3`에 `try/except`가 없음. `watchdog.py:94-99`: `status.value in (-1, 2)` 검사가 `child.is_alive()` 검사보다 앞서고 `child.exitcode`를 보지 않음. `rby1_env.py:185-187`: `except SystemFault:`에서 `self.watchdog.require()`를 호출해 `Rejected`로 전환. 수정: `finally`의 `robot.cancel_control()` 호출을 `try`로 감싸 예외 시에도 `status.value = -3`을 기록한 뒤 재발생시킨다. | `[정적 확인]` |

