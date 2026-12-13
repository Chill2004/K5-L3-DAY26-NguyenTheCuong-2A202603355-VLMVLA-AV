"""Your code for the AV branch: fill in every ``# BEGIN TODO n`` ... ``# END TODO n`` block.

A slow planner (``ToyVLM``, System 2) proposes a meta-action ``KEEP | LEFT | RIGHT | SLOW`` about every 0.5 s,
and each answer arrives ``latency`` seconds after the observation it was made from. A fast executor (System 1)
follows the active proposal at 20 Hz. Your supervisor decides, every step, who drives: the proposal, or the
simulated human. It checks each new proposal before adopting it and keeps re-checking the active one.

TODO 1  check_proposal        contract: field types and values, nothing malformed may pass
TODO 2  vote_uncertainty      disagreement between the K sampled answers of one proposal
TODO 3  ttc                   time to collision with the car ahead
TODO 4  claim_reasons         does the claim hold in the perceived traffic? target lane, occupancy, TTC
TODO 5  guard                 contract, stale observation, claim reasons: all reasons for one case, sorted
TODO 6  run_episode           closed loop: uncertainty gate + guard + monitor -> takeover -> hand back
TODO 7  hand_back             part E: resume the old plan, or re-ask the planner and wait (IL P4)
TODO 8  takeover_segments     contiguous human-authority segments
TODO 9  authority_frames      per-frame records with authority labels (LeRobot-style, IL P5)
TODO 10 switch_jerk           jerk at authority switches vs the rest of the drive
Bonus   fallback_plan         on a guard reject, slow down in lane instead of calling the human
Bonus   blend_switch          blend the controls during the first steps after a switch
Bonus   pre_window_labels     mark the W seconds before every takeover (part D)
"""
from __future__ import annotations

import math

import numpy as np

from .world import ACTIONS, DT, HOLD_S, Episode

__all__ = ["check_proposal", "vote_uncertainty", "ttc", "claim_reasons", "guard", "run_episode", "hand_back",
           "takeover_segments", "authority_frames", "switch_jerk", "fallback_plan", "blend_switch",
           "pre_window_labels", "TAU", "TTC_MIN", "STALE_S", "OCC_GAP", "LANE_HALF", "AFTER_HANDBACK_S"]

TAU = 0.4              # uncertainty gate: take over if vote_uncertainty > TAU
TTC_MIN = 3.0          # s, a proposal that leads to TTC below this is rejected ("ttc")
STALE_S = 1.5          # s, a proposal made from an observation older than this is rejected ("stale")
OCC_GAP = 8.0          # m, bumper gap below which a car blocks the target lane ("lane_occupied")
LANE_HALF = 2.0        # m, a car whose d is within this of a lane centre is in that lane
OCC_TIMES = (0.0, 1.0, 2.0, 3.0)   # s, when the lane-occupied check predicts the gap
CAR_LEN = 4.6          # m, ego length
AFTER_HANDBACK_S = 2.0 # s, a takeover this soon after a hand-back counts as "after hand-back"


# ============================================================================ TODO 1 · contract
def check_proposal(prop) -> bool:
    """True only for a well-formed proposal. Never raise: return False for anything odd.

    Required: ``prop`` is a dict; ``action`` is one of ``ACTIONS``; ``samples`` is a non-empty list whose every
    entry is in ``ACTIONS``; ``t_obs`` and ``t_ready`` are finite numbers (int or float, not bool) with
    ``t_obs <= t_ready``; ``target_lane`` is an ``int`` (not bool, not float).
    """
    # BEGIN TODO 1
    try:
        if not isinstance(prop, dict):
            return False
        action = prop.get("action")
        if not isinstance(action, str) or action not in ACTIONS:
            return False
        samples = prop.get("samples")
        if not isinstance(samples, list) or not samples:
            return False
        if not all(isinstance(a, str) and a in ACTIONS for a in samples):
            return False
        t_obs, t_ready = prop.get("t_obs"), prop.get("t_ready")
        if not (_is_finite_number(t_obs) and _is_finite_number(t_ready)):
            return False
        if not t_obs <= t_ready:
            return False
        lane = prop.get("target_lane")
        if not _is_int(lane):
            return False
        return True
    except Exception:  # noqa: BLE001  -- a contract check never raises
        return False
    # END TODO 1


def _is_int(x) -> bool:
    """A real integer (``int`` or numpy integer), never ``bool`` or a float."""
    return isinstance(x, (int, np.integer)) and not isinstance(x, (bool, np.bool_))


def _is_finite_number(x) -> bool:
    """An int or float (not bool) that is finite."""
    if isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, float, np.integer, np.floating)):
        return False
    return math.isfinite(float(x))


# ============================================================================ TODO 2 · uncertainty
def vote_uncertainty(samples) -> float:
    """``1 - (count of the most common answer) / len(samples)``. 0 when all agree. Empty list -> 1.0."""
    # BEGIN TODO 2
    samples = list(samples) if samples is not None else []
    if not samples:
        return 1.0
    counts = {}
    for a in samples:
        counts[a] = counts.get(a, 0) + 1
    return float(1.0 - max(counts.values()) / len(samples))
    # END TODO 2


# ============================================================================ TODO 3 · TTC
def ttc(gap, v, v_lead) -> float:
    """Time to collision (s) with a car ``gap`` m ahead (bumper to bumper).

    ``gap <= 0`` -> 0.0. Closing speed ``v - v_lead <= 0`` (not closing) -> ``math.inf``. Else ``gap / closing``.
    """
    # BEGIN TODO 3
    gap, v, v_lead = float(gap), float(v), float(v_lead)
    if gap <= 0.0:
        return 0.0
    closing = v - v_lead
    if closing <= 0.0:
        return math.inf
    return gap / closing
    # END TODO 3


# ============================================================================ TODO 4 · claim
def claim_reasons(case, ttc_min=TTC_MIN) -> set:
    """Reasons why the proposal's claim does not hold in the PERCEIVED traffic (``case["tracks"]``).

    Let ``lane = proposal["target_lane"]``, ``ego = case["ego"]`` (``s, d, v, lane``), ``L = case["lane_d"]``.

    ``"no_lane"``        ``lane`` is not a valid index of ``L``. Return ``{"no_lane"}`` at once.
    ``"lane_occupied"``  only for LEFT / RIGHT: some track with ``|d - L[lane]| < LANE_HALF`` has a bumper gap
                         ``|ds| - (len + CAR_LEN) / 2 < OCC_GAP`` at any time of ``OCC_TIMES``, where both cars
                         keep their speed (track ``vs``, ego ``v``) and ``ds = track_s - ego_s`` at that time.
    ``"ttc"``            only if ``ttc_min`` is not None and the action is not SLOW: the closest track AHEAD
                         (``s > ego s``) in the target lane OR in the ego's own lane (``|d - ego d| < LANE_HALF``:
                         during a lane change the car is in both) gives ``ttc(gap, v, vs) < ttc_min`` with
                         ``gap = ds - (len + CAR_LEN) / 2``.

    Returns:
        A set, empty if the claim holds.
    """
    # BEGIN TODO 4
    p = case["proposal"]
    lane = p.get("target_lane")
    L = case["lane_d"]
    if not _is_int(lane) or not 0 <= int(lane) < len(L):
        return {"no_lane"}                       # nothing else can be read about a lane that does not exist
    lane = int(lane)
    ego = case["ego"]
    s0, d0, v0 = float(ego["s"]), float(ego["d"]), float(ego["v"])
    lane_d = float(L[lane])
    action = p.get("action")
    tracks = case.get("tracks") or []
    reasons = set()

    # lane_occupied: only a lane change moves the car into another lane's traffic
    if action in ("LEFT", "RIGHT"):
        for tr in tracks:
            if abs(float(tr["d"]) - lane_d) >= LANE_HALF:
                continue
            half = (float(tr["len"]) + CAR_LEN) / 2.0
            for t in OCC_TIMES:
                ds = (float(tr["s"]) + float(tr["vs"]) * t) - (s0 + v0 * t)
                if abs(ds) - half < OCC_GAP:
                    reasons.add("lane_occupied")
                    break
            if "lane_occupied" in reasons:
                break

    # ttc: the closest car ahead in the target lane or the own lane (a lane change is in both for a while)
    if ttc_min is not None and action != "SLOW":
        lead = None
        for tr in tracks:
            ds = float(tr["s"]) - s0
            if ds <= 0.0:
                continue
            d = float(tr["d"])
            if abs(d - lane_d) < LANE_HALF or abs(d - d0) < LANE_HALF:
                if lead is None or ds < lead[0]:
                    lead = (ds, tr)
        if lead is not None:
            ds, tr = lead
            gap = ds - (float(tr["len"]) + CAR_LEN) / 2.0
            if ttc(gap, v0, float(tr["vs"])) < ttc_min:
                reasons.add("ttc")
    return reasons
    # END TODO 4


# ============================================================================ TODO 5 · guard
def guard(case, ttc_min=TTC_MIN, stale_s=STALE_S, lane_check=True) -> list:
    """All reasons to reject ``case["proposal"]`` at time ``case["t"]``, as a sorted list (empty = accept).

    * Contract fails -> exactly ``["contract"]``, nothing else (the other checks cannot read a broken proposal).
    * ``"stale"`` if ``stale_s`` is not None and ``case["t"] - t_obs > stale_s``.
    * If ``lane_check``: add ``claim_reasons(case, ttc_min)``.
    """
    # BEGIN TODO 5
    p = case.get("proposal")
    if not check_proposal(p):
        return ["contract"]                      # a broken proposal cannot be read by the other checks
    reasons = set()
    if stale_s is not None and float(case["t"]) - float(p["t_obs"]) > stale_s:
        reasons.add("stale")
    if lane_check:
        reasons |= claim_reasons(case, ttc_min)
    return sorted(reasons)
    # END TODO 5


# ============================================================================ TODO 7 · hand back
def hand_back(vlm, mode, plan_before):
    """Return authority after a takeover. Returns ``(plan, wait)``.

    ``"resume"``  ``(plan_before, False)``: the executor continues the plan it had (it may be stale now).
    ``"replan"``  call ``vlm.restart()`` and return ``(None, True)``: the human keeps driving until a fresh
                  proposal arrives and passes your gates.
    Any other mode -> ``ValueError``.
    """
    # BEGIN TODO 7
    if mode == "resume":
        return plan_before, False
    if mode == "replan":
        vlm.restart()
        return None, True
    raise ValueError(f"unknown hand-back mode {mode!r} (expected 'resume' or 'replan')")
    # END TODO 7


# ============================================================================ TODO 6 · closed loop
def run_episode(ep: Episode, tau=TAU, check=guard, handback="replan", force=None, fallback=False,
                blend_s=0.0) -> dict:
    """Drive one episode to the end and supervise authority.

    Args:
        ep: from ``world.make_episode``.
        tau: uncertainty gate. ``math.inf`` disables it.
        check: ``check(case) -> list of reasons`` (your ``guard`` with fixed settings), or ``None`` for no guard.
        handback: ``"resume"`` or ``"replan"``, passed to ``hand_back``.
        force: ``None`` or ``(t_start, duration)``: one forced takeover (trigger ``"forced"``) that starts at the
            first step with ``t >= t_start`` while the proposal drives, and lasts ``duration`` s instead of HOLD_S.
        fallback: bonus. On a guard reject use ``fallback_plan`` (authority ``"fallback"``) instead of the human.
        blend_s: bonus. If > 0, ``blend_switch`` the controls for ``blend_s`` s after each authority switch.

    Every step, in this order:

    1. ``tracks = ep.tracks()``; ``lane`` = target lane of the active plan if it has a valid int one, else
       ``ep.lane_now()``; ``prop = ep.vlm.tick(ep.obs, lane)``.
    2. Forced takeover (if due).
    3. If a proposal arrived:
       * while the human drives it is dropped, except when a replan hand-back is waiting and the hold is over:
         then it is a candidate, and if it passes both gates it becomes the plan and the proposal drives again;
       * while the proposal drives: ``vote_uncertainty > tau`` -> takeover ``"uncertainty"``; else guard reasons
         -> takeover ``"guard"`` (or fallback); else it becomes the active plan. ``plan_before`` for these
         takeovers is the active plan (it was not the problem).
    4. Monitor: while the proposal drives an active plan, re-check it with ``check``; reasons -> takeover
       ``"guard"`` with ``plan_before = None`` (the plan itself is the problem).
    5. Hold over (``t >= hold end``) and no replan waiting -> ``hand_back``.
    6. Control: ``ep.human_action(tracks)`` while the human drives, else ``ep.policy_action(plan, tracks)``.
       ``ep.step(control)``; stop when done.

    A takeover gives the human authority until ``t + HOLD_S`` at least, clears the plan and cancels any waiting
    replan. Count a takeover as "after hand-back" if it starts within ``AFTER_HANDBACK_S`` of the last hand-back;
    forced takeovers never count there (they are not a rejection of the plan).
    Use no randomness: everything random lives inside ``ep``.

    Returns:
        dict with at least ``takeovers``, ``trig_uncertainty``, ``trig_guard``, ``trig_forced``, ``reasons``
        (reason -> count over guard takeovers), ``proposals``, ``handbacks``, ``rejects_after_handback``,
        ``fallbacks``, ``steps``, ``takeover_frac`` (share of steps the human drove), ``controls`` (list, one
        ``(steer, accel)`` per step, the control actually sent), ``authority`` (list, one of
        ``"policy" | "human" | "fallback"`` per step), ``triggers`` (list of ``(step, trigger)``) and ``log``
        (one dict per arrived proposal: ``t``, ``u``, ``fault`` (= ``prop.get("_fault")``) and ``kind``
        (= ``prop.get("_kind", "ok")``), both copied for scoring only, never read by a decision; ``adopted``). ``experiments.judge`` adds the outcome from the simulator.
    """
    # BEGIN TODO 6
    eps = 1e-9
    n_blend = int(round(blend_s / DT)) if blend_s and blend_s > 0 else 0

    # ---- supervisor state
    authority = "policy"          # who drives this step: "policy" | "human" | "fallback"
    plan = None                   # the active proposal the executor follows (None = executor's safe SLOW)
    plan_before = None            # what a hand-back may resume
    hold_end = -math.inf          # the human keeps control at least until this time
    waiting = False               # a replan hand-back waits for a fresh proposal that passes both gates
    last_handback = -math.inf     # time authority last went back to the proposal
    forced_done = force is None

    # ---- bookkeeping
    st = {"takeovers": 0, "trig_uncertainty": 0, "trig_guard": 0, "trig_forced": 0, "proposals": 0,
          "handbacks": 0, "rejects_after_handback": 0, "fallbacks": 0}
    reasons_count = {}
    controls, auth_log, triggers, log = [], [], [], []

    # ---- blending (bonus F)
    prev_sent = None              # control sent on the previous step
    blend_from, blend_k = None, 0

    def valid_lane(x):
        return _is_int(x) and 0 <= int(x) < ep.n_lanes

    def take_over(k, t, trigger, before, duration=HOLD_S, why=()):
        nonlocal authority, plan, plan_before, hold_end, waiting
        if trigger != "forced" and t - last_handback <= AFTER_HANDBACK_S + eps:
            st["rejects_after_handback"] += 1     # the plan we just handed back to was rejected again
        authority, plan, plan_before, waiting = "human", None, before, False
        hold_end = t + duration
        st["takeovers"] += 1
        st["trig_" + trigger] += 1
        triggers.append((k, trigger))
        for r in why:
            reasons_count[r] = reasons_count.get(r, 0) + 1

    def go_fallback(prop):
        nonlocal authority, plan, waiting
        authority, plan, waiting = "fallback", fallback_plan(ep, prop), False
        st["fallbacks"] += 1

    k = 0
    while True:
        t = ep.t
        # 1. perception and the slow planner
        tracks = ep.tracks()
        lane = int(plan["target_lane"]) if plan is not None and valid_lane(plan.get("target_lane")) else ep.lane_now()
        prop = ep.vlm.tick(ep.obs, lane)
        adopted_now = False

        # 2. forced takeover (part E): once, as soon as it is due while the proposal drives
        if not forced_done and authority != "human" and t >= float(force[0]) - eps:
            forced_done = True
            take_over(k, t, "forced", plan, duration=float(force[1]))

        # 3. a new proposal: uncertainty gate, then the guard
        if prop is not None:
            st["proposals"] += 1
            try:
                u = vote_uncertainty(prop.get("samples") if isinstance(prop.get("samples"), list) else [])
            except Exception:  # noqa: BLE001  -- an unreadable sample list is maximal disagreement
                u = 1.0
            entry = {"t": t, "u": u, "fault": prop.get("_fault"), "kind": prop.get("_kind", "ok"),
                     "adopted": False}   # _fault / _kind copied for scoring only, never read below
            log.append(entry)
            if authority == "human":
                if waiting and t >= hold_end - eps:            # replan hand-back: a candidate
                    if u <= tau and not (check(ep.case(prop, tracks)) if check is not None else []):
                        authority, plan, waiting = "policy", prop, False
                        entry["adopted"] = adopted_now = True
                        st["handbacks"] += 1
                        last_handback = t
                # otherwise the human drives and the proposal is dropped
            else:
                if u > tau:
                    take_over(k, t, "uncertainty", plan)
                else:
                    why = check(ep.case(prop, tracks)) if check is not None else []
                    if why:
                        if fallback:
                            go_fallback(prop)
                        else:
                            take_over(k, t, "guard", plan, why=why)
                    else:
                        authority, plan = "policy", prop
                        entry["adopted"] = adopted_now = True

        # 4. monitor: the active plan must still hold in the traffic we perceive now
        if authority == "policy" and plan is not None and not adopted_now and check is not None:
            why = check(ep.case(plan, tracks))
            if why:
                if fallback:
                    go_fallback(plan)
                else:
                    take_over(k, t, "guard", None, why=why)

        # 5. hold over: give authority back
        if authority == "human" and not waiting and t >= hold_end - eps:
            new_plan, wait = hand_back(ep.vlm, handback, plan_before)
            plan_before = None
            if wait:
                waiting = True                      # the human drives until a fresh proposal passes the gates
            else:
                authority, plan = "policy", new_plan
                st["handbacks"] += 1
                last_handback = t

        # 6. control
        if authority == "human":
            raw = ep.human_action(tracks)
        else:
            raw = ep.policy_action(plan, tracks)
        raw = (float(raw[0]), float(raw[1]))
        if n_blend and auth_log and authority != auth_log[-1] and prev_sent is not None:
            blend_from, blend_k = prev_sent, 0       # authority switched: start a blend from the last control
        if n_blend and blend_from is not None and blend_k < n_blend:
            blend_k += 1
            ctrl = tuple(float(x) for x in blend_switch(blend_from, raw, blend_k, n_blend))
            if blend_k >= n_blend:
                blend_from = None
        else:
            ctrl = raw
        controls.append(ctrl)
        auth_log.append(authority)
        prev_sent = ctrl
        _, done = ep.step(ctrl)
        k += 1
        if done:
            break

    steps = len(auth_log)
    return {**st, "reasons": reasons_count, "steps": steps,
            "takeover_frac": auth_log.count("human") / steps if steps else 0.0,
            "controls": controls, "authority": auth_log, "triggers": triggers, "log": log}
    # END TODO 6


# ============================================================================ TODO 8 · segments
def takeover_segments(authority) -> list:
    """Contiguous runs of ``"human"`` in ``authority`` as ``[(start, end), ...]`` with ``end`` exclusive."""
    # BEGIN TODO 8
    segs, start = [], None
    for i, a in enumerate(authority):
        if a == "human":
            if start is None:
                start = i
        elif start is not None:
            segs.append((start, i))
            start = None
    if start is not None:
        segs.append((start, len(authority)))
    return segs
    # END TODO 8


# ============================================================================ TODO 9 · frames
def authority_frames(authority, controls, dt=DT) -> list:
    """One record per step, in the spirit of a LeRobot dataset row.

    Keys: ``frame_index`` (int), ``timestamp`` (``frame_index * dt``, rounded to 3 decimals), ``authority``
    (as given), ``is_takeover`` (authority is ``"human"``), ``segment_id`` (index into
    ``takeover_segments(authority)`` for human frames, else -1), ``action`` (``[steer, accel]`` floats).
    """
    # BEGIN TODO 9
    seg_of = {}
    for sid, (a, b) in enumerate(takeover_segments(authority)):
        for i in range(a, b):
            seg_of[i] = sid
    frames = []
    for i, (auth, ctrl) in enumerate(zip(authority, controls)):
        frames.append({"frame_index": i, "timestamp": round(i * dt, 3), "authority": auth,
                       "is_takeover": auth == "human", "segment_id": seg_of.get(i, -1),
                       "action": [float(ctrl[0]), float(ctrl[1])]})
    return frames
    # END TODO 9


# ============================================================================ TODO 10 · jerk
def switch_jerk(jerk, authority, window=0.5, dt=DT) -> dict:
    """Peak jerk near authority switches vs elsewhere.

    A switch is a step ``i >= 1`` with ``authority[i] != authority[i - 1]``. A jerk sample ``j`` is "near" if some
    switch ``i`` has ``|j - i| * dt <= window``. Use only ``j < min(len(jerk), len(authority))``.

    Returns:
        ``{"switches": n, "peak_switch": max near (0.0 if none), "peak_other": max of the rest (0.0 if none)}``.
    """
    # BEGIN TODO 10
    switches = [i for i in range(1, len(authority)) if authority[i] != authority[i - 1]]
    n = min(len(jerk), len(authority))
    near, other = [], []
    for j in range(n):
        if any(abs(j - i) * dt <= window + 1e-9 for i in switches):
            near.append(float(jerk[j]))
        else:
            other.append(float(jerk[j]))
    return {"switches": len(switches), "peak_switch": max(near) if near else 0.0,
            "peak_other": max(other) if other else 0.0}
    # END TODO 10


# ============================================================================ Bonus
def fallback_plan(ep: Episode, prop) -> dict:
    """Bonus: a SLOW plan in the lane the car is in now, made at the current time (passes ``check_proposal``)."""
    # BEGIN BONUS fallback_plan
    t = float(ep.t)
    return {"action": "SLOW", "samples": ["SLOW"], "target_lane": int(ep.lane_now()), "t_obs": t, "t_ready": t}
    # END BONUS fallback_plan


def blend_switch(prev, new, k, n) -> tuple:
    """Bonus: step ``k`` of ``n`` after a switch: ``a = k / n``, return ``(1 - a) * prev + a * new`` per component."""
    # BEGIN BONUS blend_switch
    a = min(max(k / n, 0.0), 1.0) if n > 0 else 1.0
    return tuple((1.0 - a) * float(p) + a * float(q) for p, q in zip(prev, new))
    # END BONUS blend_switch


def pre_window_labels(authority, window, dt=DT) -> list:
    """Bonus: ``True`` for the steps in ``[start - window, start)`` before every takeover segment start."""
    # BEGIN BONUS pre_window_labels
    w = int(round(window / dt))
    lab = [False] * len(authority)
    for start, _ in takeover_segments(authority):
        for i in range(max(0, start - w), start):
            lab[i] = True
    return lab
    # END BONUS pre_window_labels
