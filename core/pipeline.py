import sys
import tempfile
import threading
from pathlib import Path
from threading import Event

from core import ai_analyzer, audio, cache, downloader, layouts, metrics as run_metrics
from core import transcriber, video_ops
from core.config import OUTPUT_DIR, TEMP_DIR
from core.exceptions import PipelineCancelledError, check_cancelled
from core.options import ProcessingOptions
from utils.normalize import normalize_clips
from utils.report import register_project, save_report


def _emit(progress_callback, stage, percent, message):
    if progress_callback:
        progress_callback(stage, percent, message)


def _monotonic_emitter(progress_callback, floor: int):
    """Emissor que nunca deixa o percentual recuar (downloads e render emitem juntos)."""
    lock = threading.Lock()
    last = [floor]

    def emit(stage, percent, message):
        if not progress_callback:
            return
        with lock:
            last[0] = max(int(percent), last[0])
            current = last[0]
        progress_callback(stage, current, message)

    return emit


def _cleanup_temp_residuals(temp_dir: Path | None = None) -> None:
    """Remove arquivos temporarios residuais (.part, .ytdl, autocut_*) em temp/."""
    target = temp_dir or TEMP_DIR
    if not target.exists():
        return
    for pattern in ("*.part", "*.ytdl", "autocut_*"):
        for item in target.glob(pattern):
            try:
                if item.is_file():
                    item.unlink()
            except OSError:
                pass


def _open_section_fetcher(
    yt_link, url_info: dict, out_dir: Path, options: ProcessingOptions, cancel_event
) -> downloader.SectionFetcher:
    """Cria o fetcher cedo e ja consulta os formatos do video em segundo plano."""
    fetcher = downloader.SectionFetcher(
        yt_link,
        str(out_dir / ".sources"),
        cookie_opts=url_info.get("cookie_opts"),
        cancel_event=cancel_event,
        encoder=options.encoder,
    )
    _warm_video_info(fetcher)
    return fetcher


def _warm_video_info(fetcher: downloader.SectionFetcher) -> None:
    """A consulta roda enquanto a transcricao e a IA trabalham; se falhar, o proprio
    fetcher tenta de novo na hora de baixar o primeiro trecho."""

    def _run() -> None:
        try:
            fetcher._get_info()
        except Exception:  # noqa: BLE001 - so adianta trabalho
            pass

    threading.Thread(target=_run, name="info-video", daemon=True).start()


def _cut_all_from_url(
    fetcher: downloader.SectionFetcher,
    audio_path: str,
    clips,
    total_duration: float,
    out_dir: Path,
    options: ProcessingOptions,
    segments,
    progress_callback,
    cancel_event: Event | None,
    source_hash: str | None,
    metrics: run_metrics.RunMetrics | None = None,
) -> list[str]:
    """Renderiza baixando so o video dos trechos finais (janela com padding)."""
    windows = [
        video_ops._cut_window(c["start"], c["end"], total_duration, options.padding_s)
        for c in clips
    ]
    emit = _monotonic_emitter(progress_callback, 70)

    def section_progress(stage, _percent, message):
        # o fetcher reporta 0-100 dos trechos; aqui so atualiza a mensagem, sem
        # avancar a barra (a faixa 70-92 pertence ao render dos clipes)
        emit(stage, 70, message)

    fetcher.progress_callback = section_progress if progress_callback else None
    fetcher.total = len(set(windows))
    try:
        # downloads comecam ja (3 em paralelo) e se sobrepoem ao render dos primeiros
        fetcher.prefetch(windows)
        return video_ops.cut_all(
            None,
            clips,
            total_duration,
            out_dir,
            options=options,
            segments=segments,
            progress_callback=emit if progress_callback else None,
            cancel_event=cancel_event,
            source_resolver=lambda _idx, start, end: (fetcher.get(start, end), start),
            audio_path=audio_path,
            source_hash=source_hash,
        )
    finally:
        fetcher.close()
        if metrics is not None:
            _record_section_stats(metrics, fetcher)


def _record_section_stats(metrics, fetcher) -> None:
    try:
        stats = fetcher.stats()
    except Exception:
        return
    if not isinstance(stats, dict):
        return
    metrics.add_seconds(run_metrics.STAGE_SECTIONS, stats.get("segundos") or 0.0)
    metrics.note(
        run_metrics.STAGE_SECTIONS,
        quantidade=int(stats.get("quantidade") or 0),
        reaproveitados=int(stats.get("reaproveitados") or 0),
    )


def run(
    yt_link=None,
    video_path=None,
    output_dir=None,
    progress_callback=None,
    force=False,
    options: ProcessingOptions | None = None,
    cancel_event: Event | None = None,
    review_callback=None,
    metrics: run_metrics.RunMetrics | None = None,
):
    options = (options or ProcessingOptions.from_env_or_config()).normalize()
    check_cancelled(cancel_event)

    if not yt_link and not video_path:
        raise ValueError("Informe yt_link ou video_path.")

    out_root = Path(output_dir) if output_dir else OUTPUT_DIR
    metrics = metrics or run_metrics.RunMetrics(options)
    metrics.origem = "link" if yt_link else "arquivo"
    run_status, run_error = run_metrics.STATUS_FAILED, ""
    fetcher: downloader.SectionFetcher | None = None
    try:
        url_info: dict | None = None
        if yt_link:
            # o modelo carrega enquanto o audio baixa
            transcriber.preload_async(
                options.whisper_model, options.whisper_compute_type
            )
            # So o audio: transcricao/IA/revisao nao precisam do video. O video e baixado
            # depois, apenas nos trechos dos clipes aprovados.
            _emit(progress_callback, "baixando_audio", 0, "Baixando audio...")

            last_scaled = [0]

            def download_progress(stage, percent, message):
                check_cancelled(cancel_event)
                scaled = int(percent * 0.1)
                if scaled == last_scaled[0]:
                    return
                last_scaled[0] = scaled
                _emit(progress_callback, stage, scaled, message)

            downloads_dir = out_root / "_downloads"
            with metrics.stage(run_metrics.STAGE_AUDIO):
                url_info = downloader.download_audio(
                    yt_link,
                    diretorio_saida=str(downloads_dir),
                    progress_callback=download_progress if progress_callback else None,
                    cancel_event=cancel_event,
                )
            if not url_info:
                raise RuntimeError("Falha ao baixar o audio.")
            media_path = str(url_info["audio_path"])
            video_stem = str(url_info["stem"])
            metrics.note(
                run_metrics.STAGE_AUDIO, reaproveitado=bool(url_info.get("reused"))
            )
            metrics.titulo = str(url_info.get("title") or video_stem)
        else:
            media_path = str(video_path)
            video_stem = Path(media_path).stem
            metrics.titulo = video_stem

        check_cancelled(cancel_event)
        out_dir = out_root / video_stem
        if url_info is not None:
            fetcher = _open_section_fetcher(
                yt_link, url_info, out_dir, options, cancel_event
            )

        layout = layouts.get_layout(options.layout_id)
        batch = transcriber.uses_batch()
        # Em lote as palavras ja saem prontas: guardar evita retranscrever cada clipe.
        # No sequencial (CPU) elas custam tempo, entao so quando o modo pede.
        need_full_words = batch or (
            (options.captions_enabled or layout.dynamic)
            and options.caption_transcribe_mode == "full"
        )

        key = cache.make_key(
            media_path,
            options.whisper_model,
            options.language,
            options.whisper_compute_type,
            word_timestamps=need_full_words,
            engine=transcriber.BATCH_ENGINE if batch else "",
        )

        with metrics.stage(run_metrics.STAGE_TRANSCRIPTION):
            segments = None if force else cache.load_transcript(out_dir, key)
            transcript_cached = segments is not None
            if segments is not None:
                _emit(
                    progress_callback,
                    "transcricao",
                    20,
                    "Transcricao em cache, pulando...",
                )
            else:
                if not yt_link:
                    # arquivo local: o modelo carrega enquanto o audio e extraido
                    transcriber.preload_async(
                        options.whisper_model, options.whisper_compute_type
                    )
                with tempfile.TemporaryDirectory(prefix="autocut_pipeline_") as tmp_dir:
                    check_cancelled(cancel_event)
                    _emit(progress_callback, "audio", 15, "Extraindo audio...")
                    audio_path = audio.extract_audio(
                        media_path, tmp_dir, cancel_event=cancel_event
                    )

                    check_cancelled(cancel_event)
                    _emit(progress_callback, "transcricao", 20, "Transcrevendo audio...")
                    last_trans_pct = [20]

                    def transcribe_progress(frac: float) -> None:
                        check_cancelled(cancel_event)
                        pct = 20 + int(frac * 28)
                        if pct <= last_trans_pct[0]:
                            return
                        last_trans_pct[0] = pct
                        _emit(
                            progress_callback,
                            "transcricao",
                            pct,
                            f"Transcrevendo audio... {int(round(frac * 100))}%",
                        )

                    segments = transcriber.transcribe(
                        audio_path,
                        word_timestamps=need_full_words,
                        model_name=options.whisper_model,
                        language=options.language,
                        compute_type=options.whisper_compute_type,
                        cancel_event=cancel_event,
                        progress_callback=transcribe_progress if progress_callback else None,
                        batched=True,
                    )

                cache.save_transcript(out_dir, key, segments)
        metrics.note(run_metrics.STAGE_TRANSCRIPTION, em_cache=transcript_cached)

        check_cancelled(cancel_event)
        if segments:
            analysis_key = cache.make_analysis_key(
                key,
                focus=options.focus_instruction,
                max_clips=options.max_clips,
                min_viral_score=options.min_viral_score,
                min_clip_duration=options.min_clip_duration,
                max_clip_duration=options.max_clip_duration,
                ai_model=options.ai_model,
                ai_reasoning_effort=options.ai_reasoning_effort,
            )
            with metrics.stage(run_metrics.STAGE_ANALYSIS):
                cached_clips = (
                    None if force else cache.load_analysis(out_dir, analysis_key)
                )
            if cached_clips is not None:
                metrics.note(run_metrics.STAGE_ANALYSIS, em_cache=True)
                _emit(
                    progress_callback,
                    "analise",
                    60,
                    "Análise de IA em cache, pulando...",
                )
                clips = cached_clips
            else:
                focus = options.focus_instruction
                msg = (
                    f"Analisando com IA (foco: {focus[:60]})..."
                    if focus
                    else "Analisando com IA..."
                )
                _emit(progress_callback, "analise", 50, msg)
                with metrics.stage(run_metrics.STAGE_ANALYSIS):
                    clips = ai_analyzer.analyze(
                        segments,
                        progress_callback=progress_callback,
                        options=options,
                        cancel_event=cancel_event,
                        metrics=metrics,
                    )
                cache.save_analysis(out_dir, analysis_key, clips)
        else:
            clips = []

        check_cancelled(cancel_event)
        _emit(progress_callback, "normalizacao", 65, "Ajustando duracao dos clipes...")
        total_duration = (url_info or {}).get("duration") or video_ops.get_duration(
            media_path
        )
        if total_duration:
            metrics.duracao_video_s = round(float(total_duration), 3)
        clips = normalize_clips(
            clips,
            segments,
            total_duration,
            options.min_clip_duration,
            options.max_clip_duration,
            options.pause_gap,
        )

        if options.review_before_render and review_callback is not None and clips:
            _emit(progress_callback, "revisao", 68, "Aguardando revisão dos cortes pelo usuário...")
            reviewed = review_callback(list(clips))
            check_cancelled(cancel_event)
            if not reviewed:
                raise PipelineCancelledError("Nenhum corte selecionado na revisão.")
            clips = list(reviewed)

        check_cancelled(cancel_event)
        _emit(progress_callback, "corte", 70, "Cortando clipes...")
        # hash da fonte ja calculado na chave do cache (nao reler o arquivo por clipe)
        source_hash = key.get("video_hash") or None
        with metrics.stage(run_metrics.STAGE_CUT):
            if fetcher is None:
                clip_paths = video_ops.cut_all(
                    media_path,
                    clips,
                    total_duration,
                    out_dir,
                    options=options,
                    segments=segments,
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                    source_hash=source_hash,
                )
            else:
                clip_paths = _cut_all_from_url(
                    fetcher,
                    media_path,
                    clips,
                    total_duration,
                    out_dir,
                    options,
                    segments,
                    progress_callback,
                    cancel_event,
                    source_hash,
                    metrics,
                )

        check_cancelled(cancel_event)
        for clip in clips:
            clip.setdefault("layout", options.layout_id)
        _emit(progress_callback, "relatorio", 95, "Gerando relatorio...")
        report_path = save_report(clips, out_dir, clip_paths)
        project_entry = register_project(
            video_name=video_stem,
            project_dir=out_dir,
            report_path=report_path,
            clips=clips,
            clip_paths=clip_paths,
            video_path=media_path,
            yt_link=yt_link,
        )

        _emit(progress_callback, "concluido", 100, "Concluido")

        metrics.finish(run_metrics.STATUS_DONE)
        run_status = run_metrics.STATUS_DONE
        return {
            "clips": clips,
            "clip_paths": clip_paths,
            "report_path": report_path,
            "project": project_entry,
            "metrics": metrics.to_dict(),
        }
    except PipelineCancelledError as exc:
        run_status, run_error = run_metrics.STATUS_CANCELLED, str(exc)
        raise
    except Exception as exc:
        run_status, run_error = run_metrics.STATUS_FAILED, str(exc)
        raise
    finally:
        if fetcher is not None:
            fetcher.close()
        _cleanup_temp_residuals()
        metrics.finish(run_status, run_error)
        try:
            run_metrics.append_history(run_metrics.history_path(out_root), metrics)
        except OSError:
            pass


def _cli_progress(stage, percent, message):
    print(f"[{percent:3d}%] {stage}: {message}", flush=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="AutoCortesBR pipeline")
    parser.add_argument("alvo", help="Caminho do video ou URL")
    parser.add_argument(
        "--force", action="store_true", help="Ignora o cache e retranscreve"
    )
    parser.add_argument(
        "--captions", action="store_true", help="Gera legendas dinamicas"
    )
    parser.add_argument(
        "--foco", default="", help="Regra extra: em que a IA deve focar"
    )
    args = parser.parse_args()

    entrada = (
        {"yt_link": args.alvo}
        if args.alvo.startswith(("http://", "https://"))
        else {"video_path": args.alvo}
    )

    options = ProcessingOptions.from_env_or_config(
        captions_enabled=args.captions,
        focus_instruction=args.foco,
    )

    try:
        result = run(
            progress_callback=_cli_progress,
            force=args.force,
            options=options,
            **entrada,
        )
    except PipelineCancelledError as exc:
        print(f"Cancelado: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(130)
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)

    print()
    print(f"Clipes gerados: {len(result['clip_paths'])}")
    for path in result["clip_paths"]:
        print(f"  {path}")
    print(f"Relatorio: {result['report_path']}")
