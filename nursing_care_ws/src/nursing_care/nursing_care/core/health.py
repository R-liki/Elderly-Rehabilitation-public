"""Health alert state machine (pure Python, no ROS imports).

The design follows the "noise reduction -> confirm -> escalate" rule:
  * a mild abnormal reading must persist for N consecutive samples AND for at
    least ``min_duration_s`` seconds before a warning alert is raised;
  * a warning alert enters ``pending_confirm`` and waits for an acknowledgement
    (elder voice confirm or caregiver click) for ``confirm_timeout_s`` seconds;
  * when the timeout expires, or when an emergency threshold is reached, the
    alert is escalated immediately;
  * after ``recovery_samples`` consecutive normal samples the alert resolves;
  * an ``acknowledged`` alert is not "cured": if abnormal samples keep coming
    for ``renotify_after_ack_s`` seconds it is escalated again;
  * an ``emergency`` alert can only be acknowledged by a caregiver (source
    ``"caregiver"``); an elder "I'm fine" ack is refused for emergencies.

Device-level alerts (``kind == "device"``) cover monitoring loss, not vitals:
  * a wrist band that stays offline for ``offline_escalate_s`` seconds raises a
    device alert (level ``warning``, state ``escalated``) so the caregiver
    knows the elder is currently unmonitored; like emergencies it can only be
    acknowledged by a caregiver;
  * a battery below ``battery_low_pct`` emits a throttled ``device_low_battery``
    event (hysteresis re-arm at +5 %).

Thresholds can be personalised per elder: an elder dict may carry a
``health_overrides`` mapping with flat :class:`HealthConfig` field names
(e.g. a bedridden elder whose resting heart rate runs higher).  Overrides are
merged over the global config and validated the same way.

This module is deliberately free of rclpy so it can be tested on any machine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import math
import time
import uuid
from typing import Dict, Iterable, List, Optional


class AlertLevel(str, Enum):
    WARNING = "warning"
    EMERGENCY = "emergency"


class AlertState(str, Enum):
    PENDING_CONFIRM = "pending_confirm"
    ACKNOWLEDGED = "acknowledged"
    ESCALATED = "escalated"
    RESOLVED = "resolved"


# Alert kinds: vitals (heart rate / SpO2) vs device (monitoring loss).
KIND_VITALS = "vitals"
KIND_DEVICE = "device"


@dataclass
class HealthConfig:
    """Thresholds and noise-filter parameters (demo values, not medical advice)."""

    hr_high: float = 110.0
    hr_low: float = 50.0
    spo2_low: float = 93.0
    hr_emergency_high: float = 130.0
    hr_emergency_low: float = 40.0
    spo2_emergency_low: float = 90.0

    consecutive_samples: int = 3
    min_duration_s: float = 5.0
    confirm_timeout_s: float = 15.0
    recovery_samples: int = 3
    renotify_after_ack_s: float = 60.0

    hr_valid_min: float = 25.0
    hr_valid_max: float = 220.0
    spo2_valid_min: float = 50.0
    spo2_valid_max: float = 100.0

    # device-level monitoring
    offline_escalate_s: float = 300.0
    battery_low_pct: float = 20.0

    def validate(self) -> None:
        """Reject threshold sets that would silently disable a safety rule.

        In particular the validity range must cover the emergency thresholds:
        otherwise an emergency sample would be discarded as "invalid" before
        it could ever escalate.
        """
        c = self
        if not (c.hr_emergency_high > c.hr_high > c.hr_low > c.hr_emergency_low):
            raise ValueError(
                "heart-rate thresholds must satisfy "
                "hr_emergency_high > hr_high > hr_low > hr_emergency_low"
            )
        if not (c.spo2_emergency_low < c.spo2_low):
            raise ValueError("spo2_emergency_low must be < spo2_low")
        if not (c.hr_valid_min <= c.hr_emergency_low and c.hr_emergency_high <= c.hr_valid_max):
            raise ValueError("heart-rate validity range must cover the emergency thresholds")
        if not (c.spo2_valid_min <= c.spo2_emergency_low and c.spo2_low <= c.spo2_valid_max):
            raise ValueError("SpO2 validity range must cover the emergency thresholds")
        if c.consecutive_samples < 1 or c.recovery_samples < 1:
            raise ValueError("consecutive_samples / recovery_samples must be >= 1")
        if c.min_duration_s < 0 or c.confirm_timeout_s <= 0 or c.renotify_after_ack_s < 0:
            raise ValueError("durations must be >= 0 (confirm_timeout_s > 0)")
        if c.offline_escalate_s <= 0:
            raise ValueError("offline_escalate_s must be > 0")
        if not (0.0 < c.battery_low_pct <= 100.0):
            raise ValueError("battery_low_pct must be in (0, 100]")

    def with_overrides(self, overrides: Optional[dict]) -> "HealthConfig":
        """Return a copy with flat field-name overrides applied (validated)."""
        if not overrides:
            return self
        known = set(self.__dataclass_fields__)
        unknown = set(overrides) - known
        if unknown:
            raise ValueError(f"unknown health override fields: {sorted(unknown)}")
        data = asdict(self)
        data.update(overrides)
        merged = HealthConfig(**data)
        merged.validate()
        return merged

    @classmethod
    def from_dict(cls, data: dict) -> "HealthConfig":
        thresholds = data.get("thresholds", {})
        noise = data.get("noise_filter", {})
        validity = data.get("validity", {})
        device = data.get("device", {})
        cfg = cls(
            hr_high=float(thresholds.get("hr_high", cls.hr_high)),
            hr_low=float(thresholds.get("hr_low", cls.hr_low)),
            spo2_low=float(thresholds.get("spo2_low", cls.spo2_low)),
            hr_emergency_high=float(
                thresholds.get("hr_emergency_high", cls.hr_emergency_high)
            ),
            hr_emergency_low=float(
                thresholds.get("hr_emergency_low", cls.hr_emergency_low)
            ),
            spo2_emergency_low=float(
                thresholds.get("spo2_emergency_low", cls.spo2_emergency_low)
            ),
            consecutive_samples=int(
                noise.get("consecutive_samples", cls.consecutive_samples)
            ),
            min_duration_s=float(noise.get("min_duration_s", cls.min_duration_s)),
            confirm_timeout_s=float(
                noise.get("confirm_timeout_s", cls.confirm_timeout_s)
            ),
            recovery_samples=int(noise.get("recovery_samples", cls.recovery_samples)),
            renotify_after_ack_s=float(
                noise.get("renotify_after_ack_s", cls.renotify_after_ack_s)
            ),
            hr_valid_min=float(validity.get("hr_min", cls.hr_valid_min)),
            hr_valid_max=float(validity.get("hr_max", cls.hr_valid_max)),
            spo2_valid_min=float(validity.get("spo2_min", cls.spo2_valid_min)),
            spo2_valid_max=float(validity.get("spo2_max", cls.spo2_valid_max)),
            offline_escalate_s=float(
                device.get("offline_escalate_s", cls.offline_escalate_s)
            ),
            battery_low_pct=float(
                device.get("battery_low_pct", cls.battery_low_pct)
            ),
        )
        cfg.validate()
        return cfg


@dataclass
class BandSample:
    device_id: str
    heart_rate: float
    spo2: float
    battery: float
    online: bool
    timestamp: float


@dataclass
class HealthAlert:
    alert_id: str
    elder_id: str
    device_id: str
    level: str
    state: str
    heart_rate: float
    spo2: float
    message: str
    created_at: float
    updated_at: float
    ack_source: str = ""
    kind: str = KIND_VITALS  # vitals | device

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HealthEvent:
    kind: str
    elder_id: str
    message: str
    alert: Optional[HealthAlert] = None
    timestamp: float = 0.0

    def to_dict(self) -> dict:
        out = {
            "kind": self.kind,
            "elder_id": self.elder_id,
            "message": self.message,
            "timestamp": self.timestamp,
        }
        if self.alert is not None:
            out["alert"] = self.alert.to_dict()
        return out


@dataclass
class _ElderState:
    elder_id: str
    name: str
    device_id: str
    cfg: HealthConfig = field(default_factory=HealthConfig)

    state: str = "normal"  # normal | pending_confirm | acknowledged | escalated
    bad_streak: int = 0
    bad_since: Optional[float] = None
    good_streak: int = 0
    alert: Optional[HealthAlert] = None
    online: Optional[bool] = None
    invalid_streak: int = 0
    last_sample_ts: float = -1.0
    last_hr: Optional[float] = None
    last_spo2: Optional[float] = None
    last_battery: Optional[float] = None
    last_sample_at: Optional[float] = None
    offline_since: Optional[float] = None
    low_battery_reported: bool = False


class HealthMonitor:
    """Multi-elder health state machine."""

    def __init__(
        self,
        elders: Iterable[dict],
        config: Optional[HealthConfig] = None,
        alert_history_max: int = 200,
    ):
        self.cfg = config or HealthConfig()
        self.cfg.validate()
        self._alert_history_max = max(1, int(alert_history_max))
        self._alert_history: List[HealthAlert] = []
        self._by_device: Dict[str, _ElderState] = {}
        self._states: Dict[str, _ElderState] = {}
        for elder in elders:
            state = _ElderState(
                elder_id=elder["id"],
                name=elder.get("name", elder["id"]),
                device_id=elder["device_id"],
                cfg=self.cfg.with_overrides(elder.get("health_overrides")),
            )
            self._states[state.elder_id] = state
            self._by_device[state.device_id] = state

    # ------------------------------------------------------------------ API
    def on_sample(
        self, sample: BandSample, now: Optional[float] = None
    ) -> List[HealthEvent]:
        elder = self._by_device.get(sample.device_id)
        if elder is None:
            return []
        ts = float(now if now is not None else sample.timestamp)
        events: List[HealthEvent] = []

        if ts < elder.last_sample_ts:
            # out-of-order sample: ignore rather than corrupt the streak
            return []
        elder.last_sample_ts = ts

        # ---- connection state -------------------------------------------------
        if not sample.online:
            # an offline gap breaks the "consecutive abnormal" streak
            elder.bad_streak = 0
            elder.bad_since = None
            if elder.offline_since is None:
                elder.offline_since = ts
            if elder.online is not False:
                elder.online = False
                events.append(
                    HealthEvent(
                        "device_offline",
                        elder.elder_id,
                        f"{elder.name} 的手环离线，已记录设备异常",
                        None,
                        ts,
                    )
                )
            return events
        if elder.online is False:
            events.append(
                HealthEvent(
                    "device_online",
                    elder.elder_id,
                    f"{elder.name} 的手环恢复在线",
                    None,
                    ts,
                )
            )
        elder.online = True
        elder.offline_since = None

        # ---- validity ---------------------------------------------------------
        if not self._valid(elder.cfg, sample):
            # invalid frames cannot count towards a consecutive anomaly streak
            elder.bad_streak = 0
            elder.bad_since = None
            elder.invalid_streak += 1
            if elder.invalid_streak == 1 or elder.invalid_streak % 5 == 0:
                events.append(
                    HealthEvent(
                        "invalid_data",
                        elder.elder_id,
                        f"{elder.name} 的手环数据无效（心率 {sample.heart_rate:.0f}、"
                        f"血氧 {sample.spo2:.0f}），已丢弃本帧",
                        None,
                        ts,
                    )
                )
            return events
        elder.invalid_streak = 0

        elder.last_hr = float(sample.heart_rate)
        elder.last_spo2 = float(sample.spo2)
        # battery is auxiliary: a NaN/out-of-range battery must not discard an
        # otherwise valid vitals sample, it just disables the low-battery check
        battery = float(sample.battery)
        elder.last_battery = battery if math.isfinite(battery) and 0.0 <= battery <= 100.0 else None
        elder.last_sample_at = ts
        events.extend(self._check_battery(elder, battery, ts))

        level = self._classify(elder.cfg, sample)

        # ---- active alert -----------------------------------------------------
        if elder.state != "normal" and elder.alert is not None:
            alert = elder.alert
            if level == "emergency" and alert.level != AlertLevel.EMERGENCY.value:
                alert.level = AlertLevel.EMERGENCY.value
                alert.state = AlertState.ESCALATED.value
                alert.updated_at = ts
                alert.message = self._alert_message(
                    elder.name, sample, AlertLevel.EMERGENCY
                )
                elder.state = "escalated"
                elder.good_streak = 0
                events.append(
                    HealthEvent(
                        "alert_escalated",
                        elder.elder_id,
                        alert.message,
                        alert,
                        ts,
                    )
                )
                return events
            if level == "normal":
                elder.good_streak += 1
                if elder.good_streak >= elder.cfg.recovery_samples:
                    alert.state = AlertState.RESOLVED.value
                    alert.updated_at = ts
                    alert.message = f"{elder.name} 体征恢复正常，告警解除"
                    elder.state = "normal"
                    elder.bad_streak = 0
                    elder.bad_since = None
                    elder.good_streak = 0
                    events.append(
                        HealthEvent(
                            "alert_resolved",
                            elder.elder_id,
                            alert.message,
                            alert,
                            ts,
                        )
                    )
            else:
                elder.good_streak = 0
                # "acknowledged" is not "recovered": if abnormal readings keep
                # arriving for renotify_after_ack_s seconds, escalate again.
                if (
                    elder.state == "acknowledged"
                    and ts - alert.updated_at >= elder.cfg.renotify_after_ack_s
                ):
                    alert.state = AlertState.ESCALATED.value
                    alert.updated_at = ts
                    alert.message = (
                        f"{elder.name} 确认后体征仍异常（心率 {sample.heart_rate:.0f} bpm、"
                        f"血氧 {sample.spo2:.0f}%），已再次升级至护理端"
                    )
                    elder.state = "escalated"
                    events.append(
                        HealthEvent(
                            "alert_escalated",
                            elder.elder_id,
                            alert.message,
                            alert,
                            ts,
                        )
                    )
            return events

        # ---- normal state: noise filter --------------------------------------
        if level == "normal":
            elder.bad_streak = 0
            elder.bad_since = None
            return events

        if elder.bad_streak == 0:
            elder.bad_since = ts
        elder.bad_streak += 1
        duration = ts - (elder.bad_since if elder.bad_since is not None else ts)

        if level == "emergency":
            self._raise_alert(elder, sample, AlertLevel.EMERGENCY, ts, events)
            return events

        if (
            elder.bad_streak >= elder.cfg.consecutive_samples
            and duration >= elder.cfg.min_duration_s
        ):
            self._raise_alert(elder, sample, AlertLevel.WARNING, ts, events)

        return events

    def tick(self, now: Optional[float] = None) -> List[HealthEvent]:
        """Check confirmation timeouts and offline durations. Call periodically."""
        now = float(now if now is not None else time.time())
        events: List[HealthEvent] = []
        for st in self._states.values():
            if st.state == "pending_confirm" and st.alert is not None:
                if now - st.alert.created_at >= st.cfg.confirm_timeout_s:
                    st.alert.state = AlertState.ESCALATED.value
                    st.alert.updated_at = now
                    st.alert.message = (
                        f"{st.name} 的健康异常未在 "
                        f"{st.cfg.confirm_timeout_s:.0f} 秒内确认，已升级至护理端"
                    )
                    st.state = "escalated"
                    events.append(
                        HealthEvent(
                            "alert_escalated",
                            st.elder_id,
                            st.alert.message,
                            st.alert,
                            now,
                        )
                    )
            # monitoring loss: a band that stays offline too long becomes a
            # device alert (only when no vitals alert is already active)
            if (
                st.state == "normal"
                and st.online is False
                and st.offline_since is not None
                and now - st.offline_since >= st.cfg.offline_escalate_s
            ):
                self._raise_device_offline_alert(st, now, events)
        return events

    def acknowledge(
        self, elder_id: str, source: str = "elder", now: Optional[float] = None
    ) -> List[HealthEvent]:
        now = float(now if now is not None else time.time())
        st = self._states.get(elder_id)
        if st is None or st.alert is None:
            return []
        if st.state not in ("pending_confirm", "escalated"):
            return []
        if st.alert.kind == KIND_DEVICE and source != "caregiver":
            # a device alert means "the band is not monitoring"; only the
            # caregiver side can sign it off, never the elder's "I'm fine"
            return []
        if st.alert.level == AlertLevel.EMERGENCY.value and source != "caregiver":
            # emergencies must be acknowledged by a caregiver; "I'm fine" from
            # the elder (or any non-caregiver source) cannot close them
            return []
        st.alert.state = AlertState.ACKNOWLEDGED.value
        st.alert.ack_source = source
        st.alert.updated_at = now
        if source == "elder":
            st.alert.message = f"{st.name} 已确认：我没事（{st.alert.heart_rate:.0f} bpm / {st.alert.spo2:.0f}%）"
        else:
            st.alert.message = f"护理端已确认接收 {st.name} 的健康告警"
        st.state = "acknowledged"
        st.good_streak = 0
        return [
            HealthEvent(
                "alert_acknowledged",
                st.elder_id,
                st.alert.message,
                st.alert,
                now,
            )
        ]

    def reset(self, elder_id: Optional[str] = None) -> None:
        """Reset alert state (used by the demo dashboard reset button)."""
        targets = (
            [self._states[elder_id]] if elder_id in self._states else list(self._states.values())
        )
        for st in targets:
            st.state = "normal"
            st.bad_streak = 0
            st.bad_since = None
            st.good_streak = 0
            st.alert = None
            st.invalid_streak = 0
            st.offline_since = None
            st.low_battery_reported = False
        if elder_id is None:
            self._alert_history.clear()

    def alert_history(self, elder_id: Optional[str] = None) -> List[HealthAlert]:
        """All alerts raised so far (oldest first), optionally per elder."""
        if elder_id is None:
            return list(self._alert_history)
        return [a for a in self._alert_history if a.elder_id == elder_id]

    def snapshot(self) -> dict:
        out = {}
        for eid, st in self._states.items():
            out[eid] = {
                "elder_id": eid,
                "name": st.name,
                "device_id": st.device_id,
                "state": st.state,
                "heart_rate": st.last_hr,
                "spo2": st.last_spo2,
                "battery": st.last_battery,
                "online": st.online,
                "bad_streak": st.bad_streak,
                "alert": st.alert.to_dict() if st.alert is not None else None,
            }
        out["_alert_history"] = [a.to_dict() for a in self._alert_history]
        return out

    # -------------------------------------------------------------- helpers
    def _check_battery(
        self, elder: _ElderState, battery: float, ts: float
    ) -> List[HealthEvent]:
        """Throttled low-battery warning with +5 % hysteresis re-arm."""
        if not math.isfinite(battery) or not (0.0 <= battery <= 100.0):
            return []
        if battery < elder.cfg.battery_low_pct:
            if elder.low_battery_reported:
                return []
            elder.low_battery_reported = True
            return [
                HealthEvent(
                    "device_low_battery",
                    elder.elder_id,
                    f"{elder.name} 的手环电量过低（{battery:.0f}%），请及时充电",
                    None,
                    ts,
                )
            ]
        if battery >= elder.cfg.battery_low_pct + 5.0:
            elder.low_battery_reported = False
        return []

    def _valid(self, cfg: HealthConfig, s: BandSample) -> bool:
        return (
            cfg.hr_valid_min <= s.heart_rate <= cfg.hr_valid_max
            and cfg.spo2_valid_min <= s.spo2 <= cfg.spo2_valid_max
        )

    def _classify(self, cfg: HealthConfig, s: BandSample) -> str:
        if (
            s.heart_rate > cfg.hr_emergency_high
            or s.heart_rate < cfg.hr_emergency_low
            or s.spo2 < cfg.spo2_emergency_low
        ):
            return "emergency"
        if s.heart_rate > cfg.hr_high or s.heart_rate < cfg.hr_low or s.spo2 < cfg.spo2_low:
            return "warning"
        return "normal"

    def _alert_message(self, name: str, s: BandSample, level: AlertLevel) -> str:
        if level == AlertLevel.EMERGENCY:
            return (
                f"{name}：心率 {s.heart_rate:.0f} bpm、血氧 {s.spo2:.0f}%，"
                "达到紧急阈值，已立即升级护理端"
            )
        return (
            f"{name}：心率 {s.heart_rate:.0f} bpm、血氧 {s.spo2:.0f}%，持续异常，请确认"
        )

    def _remember(self, alert: HealthAlert) -> None:
        self._alert_history.append(alert)
        while len(self._alert_history) > self._alert_history_max:
            self._alert_history.pop(0)

    def _raise_alert(
        self,
        elder: _ElderState,
        sample: BandSample,
        level: AlertLevel,
        ts: float,
        events: List[HealthEvent],
    ) -> None:
        alert = HealthAlert(
            alert_id="alert_" + uuid.uuid4().hex[:8],
            elder_id=elder.elder_id,
            device_id=elder.device_id,
            level=level.value,
            state=(
                AlertState.ESCALATED.value
                if level == AlertLevel.EMERGENCY
                else AlertState.PENDING_CONFIRM.value
            ),
            heart_rate=float(sample.heart_rate),
            spo2=float(sample.spo2),
            message=self._alert_message(elder.name, sample, level),
            created_at=ts,
            updated_at=ts,
            kind=KIND_VITALS,
        )
        elder.alert = alert
        elder.state = (
            "escalated" if level == AlertLevel.EMERGENCY else "pending_confirm"
        )
        elder.bad_streak = 0
        elder.bad_since = None
        elder.good_streak = 0
        self._remember(alert)
        events.append(
            HealthEvent(
                "alert_created"
                if level == AlertLevel.WARNING
                else "alert_escalated",
                elder.elder_id,
                alert.message,
                alert,
                ts,
            )
        )

    def _raise_device_offline_alert(
        self, elder: _ElderState, ts: float, events: List[HealthEvent]
    ) -> None:
        """Monitoring-loss alert: the band has been offline too long."""
        offline_s = ts - (elder.offline_since if elder.offline_since is not None else ts)
        alert = HealthAlert(
            alert_id="alert_" + uuid.uuid4().hex[:8],
            elder_id=elder.elder_id,
            device_id=elder.device_id,
            level=AlertLevel.WARNING.value,
            state=AlertState.ESCALATED.value,
            heart_rate=float(elder.last_hr or 0.0),
            spo2=float(elder.last_spo2 or 0.0),
            message=(
                f"{elder.name} 的手环已离线 {offline_s:.0f} 秒，当前无法监测体征，"
                "已升级护理端，请检查手环"
            ),
            created_at=ts,
            updated_at=ts,
            kind=KIND_DEVICE,
        )
        elder.alert = alert
        elder.state = "escalated"
        elder.good_streak = 0
        self._remember(alert)
        events.append(
            HealthEvent(
                "alert_escalated",
                elder.elder_id,
                alert.message,
                alert,
                ts,
            )
        )
