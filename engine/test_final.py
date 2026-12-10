import itertools
import json
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import worker


def write_audio(directory, seconds=10, sample=1234):
    with wave.open(str(directory / 'system.wav'), 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(sample.to_bytes(2, 'little', signed=True) * (seconds * 16000))


def chunk_output(*words):
    return iter([SimpleNamespace(end=max(end for _, end, _ in words), words=[
        SimpleNamespace(start=start, end=end, word=text) for start, end, text in words])]), None


class FinalCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.directory / 'local-checkpoints'
        self.settings = {'whisper_model': str(self.directory / 'whisper-turbo'), 'language': 'it'}
        self.cpu = SimpleNamespace(parlo_plan={'device': 'cpu', 'backend': 'faster', 'label': 'CPU'})
        self.enterContext(patch.object(worker, 'FINAL_CHUNK_SECONDS', 4))
        self.emit = self.enterContext(patch.object(worker, 'emit'))
        write_audio(self.directory)

    def partials(self):
        return [call.kwargs['segments'] for call in self.emit.call_args_list if call.args == ('final_partial',)]

    def transcribe(self, *outputs, settings=None, progress=None):
        with patch.object(worker, 'model_for', return_value=self.cpu), \
             patch.object(worker, 'final_segments', side_effect=outputs) as infer:
            segments = worker.run_final(settings or self.settings, self.directory, progress or Mock())
        return segments, infer

    def save_all(self):
        return self.transcribe(*(chunk_output((1.1, 1.5, ' ' + text)) for text in ('Uno', 'Due', 'Tre')))[0]

    def test_resume_after_interruption_publishes_saved_text_before_inference(self):
        with self.assertRaisesRegex(RuntimeError, 'interrotto'):
            self.transcribe(chunk_output((1.1, 1.5, ' Uno')), RuntimeError('interrotto'))
        self.assertTrue((self.cache / '0.json').is_file())
        self.assertFalse((self.cache / '1.json').exists())

        self.emit.reset_mock()
        progress = Mock()
        window_lengths = []

        def resume(model, samples, *args):
            self.assertEqual([segment['text'] for segment in self.partials()[0]], ['Uno'])
            window_lengths.append(len(samples))
            return chunk_output((1.1, 1.5, ' Due' if len(window_lengths) == 1 else ' Tre'))

        with patch.object(worker, 'model_for', return_value=self.cpu), patch.object(worker, 'final_segments', side_effect=resume):
            result = worker.run_final(self.settings, self.directory, progress)
        self.assertEqual(window_lengths, [96000, 48000])
        self.assertEqual([segment['text'] for segment in result], ['Uno', 'Due', 'Tre'])
        self.assertEqual([segment['start_ms'] for segment in result], [1100, 4100, 8100])
        percents = [int(call.args[0].split()[-1][:-1]) for call in progress.update.call_args_list if call.args[0].endswith('%')]
        self.assertEqual((percents[0], percents[-1]), (40, 100))
        self.assertEqual(percents, sorted(percents))
        self.assertEqual(self.partials()[-1], result)
        with patch.object(worker, 'model_for') as load, patch.object(worker, 'mixed_audio') as mix:
            self.assertEqual(worker.run_final(self.settings, self.directory, Mock()), result)
            load.assert_not_called()
            mix.assert_not_called()

    def test_gpu_fallback_replaces_only_the_unfinished_chunk(self):
        gpu = SimpleNamespace(parlo_plan={'device': 'GPU', 'backend': 'openvino', 'label': 'GPU'})

        def interrupted():
            yield next(chunk_output((1.1, 1.5, ' Provvisorio'))[0])
            raise RuntimeError('GPU interrupted')

        responses = [chunk_output((1.1, 1.5, ' Uno')), (interrupted(), None),
                     chunk_output((1.1, 1.5, ' Due')), chunk_output((1.1, 1.5, ' Tre'))]
        with patch.object(worker, 'model_for', side_effect=[gpu, self.cpu]) as load, \
             patch.object(worker, 'final_segments', side_effect=responses) as infer, \
             patch.object(worker.acceleration, 'release'), \
             patch.object(worker.time, 'monotonic', side_effect=itertools.count(0, 11)):
            result = worker.run_final(self.settings, self.directory, Mock())
        self.assertEqual([call.args[0] for call in infer.call_args_list], [gpu, gpu, self.cpu, self.cpu])
        self.assertEqual([len(call.args[1]) for call in infer.call_args_list], [80000, 96000, 96000, 48000])
        self.assertTrue(load.call_args.kwargs['force_cpu'])
        partials = [[segment['text'] for segment in partial] for partial in self.partials()]
        provisional = partials.index(['Uno', 'Provvisorio'])
        self.assertEqual(partials[provisional + 1], ['Uno'])
        self.assertEqual([segment['text'] for segment in result], ['Uno', 'Due', 'Tre'])

    def test_setting_changes_invalidate_saved_chunks(self):
        for change in ({'whisper_model': str(self.directory / 'whisper-small')}, {'language': 'en'},
                       {'dictionary': [{'term': 'Parlo'}]}, {'microphone_voice_boost': False}):
            with self.subTest(change=change):
                self.save_all()
                self.emit.reset_mock()
                result, infer = self.transcribe(*(chunk_output((1.1, 1.5, ' Nuovo')) for _ in range(3)),
                                                settings={**self.settings, **change})
                self.assertEqual(infer.call_count, 3)
                self.assertEqual(self.partials()[0], [])
                self.assertEqual([segment['text'] for segment in result], ['Nuovo'] * 3)

    def test_audio_content_and_replaced_weights_invalidate_saved_chunks(self):
        model = Path(self.settings['whisper_model'])
        model.mkdir()
        weights = model / 'model.bin'
        weights.write_bytes(b'old')
        self.save_all()
        initial = (self.cache / 'manifest.json').read_text(encoding='utf-8')
        write_audio(self.directory, sample=5678)  # Same length and format, different samples.
        self.save_all()
        after_audio = (self.cache / 'manifest.json').read_text(encoding='utf-8')
        self.assertNotEqual(initial, after_audio)
        weights.write_bytes(b'new weights')
        self.save_all()
        self.assertNotEqual(after_audio, (self.cache / 'manifest.json').read_text(encoding='utf-8'))

    def test_corrupt_chunk_is_recomputed_and_later_valid_chunks_are_reused(self):
        self.save_all()
        damaged = self.cache / '1.json'
        wrong = json.loads(damaged.read_text(encoding='utf-8'))
        wrong['segments'][0]['start_ms'] = 'bad timestamp'
        for contents in ('{"segments":[', json.dumps(wrong)):
            with self.subTest(contents=contents):
                damaged.write_text(contents, encoding='utf-8')
                self.emit.reset_mock()
                result, infer = self.transcribe(chunk_output((1.1, 1.5, ' Recuperato')))
                infer.assert_called_once()
                self.assertEqual([segment['text'] for segment in self.partials()[0]], ['Uno', 'Tre'])
                self.assertEqual([segment['text'] for segment in result], ['Uno', 'Recuperato', 'Tre'])

    def test_overlap_assigns_words_at_the_boundary_to_a_single_chunk(self):
        write_audio(self.directory, seconds=8)
        left = chunk_output((3.4, 3.8, ' Prima'), (3.75, 4.25, ' Confine'), (4.25, 4.6, ' Dopo'))
        right = chunk_output((.4, .8, ' Prima'), (.75, 1.25, ' Confine'), (1.25, 1.6, ' Dopo'))
        result, infer = self.transcribe(left, right)
        self.assertEqual([len(call.args[1]) for call in infer.call_args_list], [80000, 80000])
        self.assertEqual([segment['text'] for segment in result], ['Prima', 'Confine Dopo'])
        self.assertEqual(result[1]['start_ms'], 3750)
        self.assertEqual(result[1]['end_ms'], 4600)

    def test_cpp_pieces_of_a_word_share_the_same_chunk(self):
        write_audio(self.directory, seconds=8)
        self.cpu.parlo_plan['backend'] = 'cpp'
        left = chunk_output((3.4, 3.7, ' Prima'), (3.75, 3.9, ' Con'), (4.1, 4.25, 'fine'))
        right = chunk_output((.4, .7, ' Prima'), (.75, .9, ' Con'), (1.1, 1.25, 'fine'))
        result, _ = self.transcribe(left, right)
        self.assertEqual([segment['text'] for segment in result], ['Prima', 'Confine'])


class FinalPipelineTests(unittest.TestCase):
    def test_two_sources_use_one_inference_and_only_channel_labels(self):
        import numpy as np
        events = []
        activity = SimpleNamespace(speaker=lambda start, end: 'Tu' if start < 2 else 'Speaker')
        samples = np.ones(48000, dtype=np.float32)
        words = [SimpleNamespace(start=1., end=1.5, word=' Ciao.'), SimpleNamespace(start=2., end=2.5, word=' Risposta.')]
        inference = Mock(return_value=(iter([SimpleNamespace(end=3., words=words)]), SimpleNamespace(duration=3.)))
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'model_for', return_value=object()), \
            patch.object(worker, 'mixed_audio', return_value=(samples, activity)), \
            patch.object(worker, 'final_segments', inference), \
            patch.object(worker, 'emit', side_effect=lambda kind, **values: events.append((kind, values))):
            directory = Path(folder)
            write_audio(directory, seconds=3)
            settings = {'diarization': True, 'whisper_model': str(directory / 'whisper-turbo'), 'language': 'it'}
            result = worker.run(settings, directory)  # Legacy diarization option is ignored.
        self.assertEqual(inference.call_count, 1)
        self.assertEqual(inference.call_args.args[2], 'mixed')
        self.assertEqual([s['speaker'] for s in result], ['Tu', 'Speaker'])
        self.assertEqual([s['text'] for s in result], ['Ciao.', 'Risposta.'])
        partials = [e[1]['segments'] for e in events if e[0] == 'final_partial']
        self.assertEqual(partials[-1], result)
        self.assertTrue(any('progresso fase' in e[1].get('text', '') for e in events))
    def test_progress_keeps_reporting_while_inference_has_no_segments(self):
        events = []
        with patch.object(worker, "emit", side_effect=lambda kind, **values: events.append(values)):
            with worker.Progress() as progress:
                progress.update("Trascrizione della call…")
                time.sleep(2.1)
        self.assertGreaterEqual(len(events), 2)
        self.assertIn("trascorsi 00:02", events[-1]["text"])
        self.assertIn("Trascrizione della call", events[-1]["text"])
        self.assertFalse(progress.thread.is_alive())

    def test_native_power_request_is_released_on_failure(self):
        kernel = SimpleNamespace(GetCurrentProcess=Mock(return_value=42),
            SetProcessInformation=Mock(return_value=1), SetThreadExecutionState=Mock(return_value=1))
        with patch.object(worker.os, "name", "nt"), patch.object(worker.ctypes, "WinDLL", create=True, return_value=kernel):
            with self.assertRaises(RuntimeError):
                with worker.inference_power():
                    raise RuntimeError("synthetic error")
        self.assertEqual([c.args[0] for c in kernel.SetThreadExecutionState.call_args_list], [0x80000001, 0x80000000])
        self.assertEqual(kernel.SetProcessInformation.call_args.args[1], 4)

    def test_memory_pressure_keeps_batches_small_and_preview_threads_bounded(self):
        self.assertEqual(worker.batch_size(1024**3), 1)
        self.assertEqual(worker.batch_size(4 * 1024**3), 2)
        self.assertEqual(worker.batch_size(8 * 1024**3), 8)
        self.assertEqual(worker.batch_size(8 * 1024**3, 64 * 1024**3), 1)
        self.assertEqual(worker.batch_size(0), 1)
        with patch.object(worker.os, "cpu_count", return_value=16), patch('psutil.cpu_count', return_value=8):
            self.assertEqual(worker.cpu_threads(), 8)
            self.assertEqual(worker.cpu_threads(True), 2)
        with patch.object(worker.os, "cpu_count", return_value=1):
            self.assertEqual(worker.cpu_threads(), 1)

    def test_cuda_batch_is_also_bounded_by_system_ram(self):
        plan = {'device': 'cuda'}
        with patch.object(worker, 'available_memory', return_value=1024**3), \
            patch.object(worker.acceleration, 'memory_total', return_value=16 * 1024**3), \
            patch.object(worker.acceleration, 'cuda_batch', return_value=16):
            self.assertEqual(worker.inference_batch(plan), 1)

    def test_batch_rechecks_memory_between_inferences_and_preserves_order(self):
        from faster_whisper import BatchedInferencePipeline
        import numpy as np
        pipeline = worker.adaptive_pipeline(SimpleNamespace(parlo_plan={'device': 'cpu'}))
        batches = []
        def forward(_pipeline, features, tokenizer, metadata, options):
            batches.append(features.tolist())
            self.assertEqual(features.tolist(), metadata)
            return metadata
        with patch.object(worker, 'inference_batch', side_effect=[4, 1, 2, 1]), \
            patch.object(BatchedInferencePipeline, 'forward', forward):
            result = pipeline.forward(np.arange(8), None, list(range(8)), None)
        self.assertEqual(batches, [[0, 1, 2, 3], [4], [5, 6], [7]])
        self.assertEqual(result, list(range(8)))

    def test_memory_failure_retries_only_unfinished_batch_and_restores_timing(self):
        from faster_whisper import BatchedInferencePipeline
        import numpy as np
        pipeline = worker.adaptive_pipeline(SimpleNamespace(parlo_plan={'device': 'cuda'}))
        batches = []
        def forward(current, features, tokenizer, metadata, options):
            batches.append(features.tolist())
            if len(features) > 2 and metadata[0] >= 4:
                current.last_speech_timestamp = 999.
                raise RuntimeError('CUDA out of memory')
            self.assertNotEqual(current.last_speech_timestamp, 999.)
            current.last_speech_timestamp = float(metadata[-1])
            return metadata
        with patch.object(worker, 'inference_batch', return_value=4), \
            patch.object(BatchedInferencePipeline, 'forward', forward), \
            patch.object(worker.acceleration, 'release'), patch.object(worker, 'emit'):
            result = pipeline.forward(np.arange(8), None, list(range(8)), None)
        self.assertEqual(batches, [[0, 1, 2, 3], [4, 5, 6, 7], [4, 5], [6, 7]])
        self.assertEqual(result, list(range(8)))

    def test_batch_does_not_hide_non_memory_errors_or_retry_size_one(self):
        from faster_whisper import BatchedInferencePipeline
        import numpy as np
        for size, message in [(4, 'decoder failure'), (1, 'CUDA out of memory')]:
            pipeline = worker.adaptive_pipeline(SimpleNamespace(parlo_plan={'device': 'cuda'}))
            with patch.object(worker, 'inference_batch', return_value=size), \
                patch.object(BatchedInferencePipeline, 'forward', side_effect=RuntimeError(message)) as forward:
                with self.assertRaisesRegex(RuntimeError, message):
                    pipeline.forward(np.arange(4), None, list(range(4)), None)
                self.assertEqual(forward.call_count, 1)

    def test_mac_idle_sleep_assertion_released_even_when_inference_fails(self):
        awake = Mock()
        with patch.object(worker.os, 'name', 'posix'), patch.object(worker.sys, 'platform', 'darwin'), patch.object(worker.subprocess, 'Popen', return_value=awake) as spawn:
            with self.assertRaises(RuntimeError):
                with worker.inference_power():
                    raise RuntimeError('synthetic failure')
        self.assertEqual(spawn.call_args.args[0][:3], ['/usr/bin/caffeinate', '-i', '-w'])
        awake.terminate.assert_called_once()
        awake.wait.assert_called_once()

if __name__ == "__main__":
    unittest.main()
