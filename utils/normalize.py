from utils.timefmt import hhmmss_to_seconds, seconds_to_timestamp


def compute_cut_points(segments, total_duration, pause_gap):
    points = [0.0, total_duration]
    for i in range(len(segments) - 1):
        gap = segments[i + 1].start - segments[i].end
        if gap >= pause_gap:
            points.append((segments[i].end + segments[i + 1].start) / 2)
    return sorted(points)


# A IA recebe e devolve tempos em segundos inteiros: o tempo real do segmento
# fica a no maximo 0,5 s do que ela respondeu. A folga cobre isso e as contas de
# duracao feitas com dois tempos arredondados.
MATCH_TOLERANCE_S = 0.75
DURATION_TOLERANCE_S = 1.0
# Ate onde procurar uma pausa ou fim de frase quando o tempo precisa mudar.
SNAP_SEARCH_S = 10.0


def _nearest(value, points, max_distance):
    """Ponto mais proximo de `value`, ou None se todos estiverem longe."""
    if not points:
        return None
    best = min(points, key=lambda p: abs(p - value))
    return best if abs(best - value) <= max_distance else None


def _expand(s, e, hook, total, min_duration):
    half = min_duration / 2
    ns = min(s, hook - half)
    ne = max(e, hook + half)

    ns = max(0.0, ns)
    ne = min(total, ne)

    if ne - ns < min_duration:
        room_left = ns
        room_right = total - ne
        if room_left >= room_right:
            ns = max(0.0, ne - min_duration)
        else:
            ne = min(total, ns + min_duration)

    return ns, ne


def _shrink(s, e, hook, max_duration):
    """Janela de `max_duration` dentro do clipe, com o gancho o mais central possivel."""
    ns = max(s, min(hook - max_duration / 2, e - max_duration))
    return ns, ns + max_duration


def _snap_start(ns, hook, seg_starts, earliest, latest):
    """Leva um inicio que caiu no meio da fala para o comeco de uma frase."""
    candidates = [
        p
        for p in seg_starts
        if earliest <= p <= min(latest, hook) and abs(p - ns) <= SNAP_SEARCH_S
    ]
    return min(candidates, key=lambda p: abs(p - ns)) if candidates else ns


def _snap_end(ne, lo, hi, cut_points, seg_ends):
    """Fim natural em [lo, hi]: de preferencia numa pausa, senao num fim de frase."""
    for points in (cut_points, seg_ends):
        candidates = [
            p for p in points if lo <= p <= hi and abs(p - ne) <= SNAP_SEARCH_S
        ]
        if candidates:
            return min(candidates, key=lambda p: abs(p - ne))
    return max(lo, min(hi, ne))


def _fit_window(clip, total, min_duration, max_duration, cut_points, seg_starts, seg_ends):
    """Janela final do clipe em segundos.

    O fim escolhido pela IA e o fim de uma frase: ele so muda quando a duracao
    obriga ou quando o tempo nao existe na transcricao.
    """
    s = hhmmss_to_seconds(clip["start"])
    e = hhmmss_to_seconds(clip["end"])
    hook = hhmmss_to_seconds(clip.get("hook", clip["start"]))

    real_start = _nearest(s, seg_starts, MATCH_TOLERANCE_S)
    real_end = _nearest(e, seg_ends, MATCH_TOLERANCE_S)
    end_is_real = real_end is not None
    s = s if real_start is None else real_start
    e = min(total, real_end if end_is_real else e)
    hook = max(s, min(e, hook)) if e > s else s

    if e - s < min_duration - DURATION_TOLERANCE_S:
        ns, ne = _expand(s, e, hook, total, min_duration)
        if ns < s:
            ns = _snap_start(ns, s, seg_starts, max(0.0, ne - max_duration), s)
        if ne <= e and end_is_real:
            return ns, e
        # esticar nunca pode terminar antes da frase que a IA escolheu
        lo = min(total, max(ns + min_duration, e))
        hi = max(lo, min(total, ns + max_duration))
        return ns, _snap_end(ne, lo, hi, cut_points, seg_ends)

    if e - s > max_duration + DURATION_TOLERANCE_S:
        ns, ne = _shrink(s, e, hook, max_duration)
        if ns > s:
            ns = _snap_start(ns, hook, seg_starts, s, hook)
            ne = min(e, ns + max_duration)
        if ne >= e and end_is_real:
            return ns, e
        lo = min(ne, max(ns + min_duration, hook))
        return ns, _snap_end(ne, lo, ne, cut_points, seg_ends)

    if end_is_real:
        return s, e
    lo = min(total, s + min_duration)
    hi = max(lo, min(total, s + max_duration))
    return s, _snap_end(e, lo, hi, (), seg_ends)


def normalize_clips(clips, segments, total_duration, min_duration, max_duration, pause_gap):
    cut_points = compute_cut_points(segments, total_duration, pause_gap)
    seg_starts = [float(seg.start) for seg in segments]
    seg_ends = [float(seg.end) for seg in segments]

    expanded = []
    for clip in clips:
        ns, ne = _fit_window(
            clip, total_duration, min_duration, max_duration,
            cut_points, seg_starts, seg_ends,
        )
        if ne <= ns:
            ne = min(total_duration, ns + min_duration)

        entry = dict(clip)
        entry["_s"] = ns
        entry["_e"] = ne
        expanded.append(entry)

    expanded.sort(key=lambda c: c["_s"])

    merged = []
    for entry in expanded:
        if merged and entry["_s"] < merged[-1]["_e"]:
            last = merged[-1]
            union_end = max(last["_e"], entry["_e"])
            if union_end - last["_s"] <= max_duration:
                last["_e"] = union_end
                if entry.get("viral_score", 0) > last.get("viral_score", 0):
                    for key, value in entry.items():
                        if key in ("start", "end", "_s", "_e"):
                            continue
                        last[key] = value
            elif entry.get("viral_score", 0) > last.get("viral_score", 0):
                merged[-1] = entry
        else:
            merged.append(entry)

    result = []
    for entry in merged:
        clip = {k: v for k, v in entry.items() if k not in ("_s", "_e")}
        clip["start"] = seconds_to_timestamp(entry["_s"])
        clip["end"] = seconds_to_timestamp(entry["_e"])
        result.append(clip)

    return result
