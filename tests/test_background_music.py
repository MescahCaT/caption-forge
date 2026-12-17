import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PyQt5.QtCore import QSettings
from moviepy import AudioClip, ColorClip, VideoFileClip

from config.music_settings import MusicPreferences, MusicSettings
from core.media_processor import VideoProcessor
from core.models import Task, TextStyle
from core.music import MusicBindings, mix_video_audio, validate_audio_file
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT


def tone(frequency, amplitude, duration, stereo=False):
    def frame(t):
        value = amplitude * np.sin(2 * np.pi * frequency * np.asarray(t))
        return np.stack((value * 0.1, value), axis=-1) if stereo else value
    return AudioClip(frame, duration=duration, fps=44100)


def sound_array(audio):
    return np.concatenate(list(audio.iter_chunks(chunksize=1024, fps=44100, logger=None)))


class TestMusicBindings(unittest.TestCase):
    def setUp(self):
        self.media = ['a.png', 'first.mp4', 'b.jpg', 'second.mov', 'third.mkv']
        self.music = ['one.wav', 'two.wav', 'three.wav']
        self.bindings = MusicBindings()

    def test_ordered_music_skips_images_and_reuses_single_track(self):
        self.assertEqual(self.bindings.assign(self.media, self.music, 'one_to_one'),
                         {1: 'one.wav', 3: 'two.wav', 4: 'three.wav'})
        self.assertEqual(self.bindings.assign(self.media, ['all.wav'], 'one_to_one'),
                         {1: 'all.wav', 3: 'all.wav', 4: 'all.wav'})
        self.assertEqual(self.bindings.assign(['image.png'], [], 'one_to_one'), {})

    def test_insufficient_music_is_explicit_and_excess_is_ignored(self):
        for music in ([], self.music[:2]):
            with self.assertRaises(ValueError):
                self.bindings.assign(self.media, music, 'one_to_one')
        self.assertEqual(self.bindings.assign(self.media, self.music + ['extra.wav'], 'one_to_one'),
                         {1: 'one.wav', 3: 'two.wav', 4: 'three.wav'})

    def test_random_cycles_without_repetition_and_retains_retry_binding(self):
        media = [f'{i}.mp4' for i in range(7)]
        first = self.bindings.assign(media, self.music, 'random').copy()
        self.assertEqual(set(first.values()), set(self.music))
        self.assertEqual(set(first[i] for i in range(3)), set(self.music))
        self.assertEqual(set(first[i] for i in range(3, 6)), set(self.music))
        with patch('random.shuffle', side_effect=AssertionError('unchanged inputs reshuffled')):
            again = self.bindings.assign(media.copy(), self.music.copy(), 'random')
        self.assertEqual(first, again)
        self.assertEqual({i: again[i] for i in (1, 5)}, {i: first[i] for i in (1, 5)})

    def test_changed_lists_or_mode_rebuild_mapping(self):
        self.bindings.assign(self.media, self.music, 'random')
        self.assertEqual(self.bindings.assign(self.media, self.music, 'one_to_one'),
                         {1: 'one.wav', 3: 'two.wav', 4: 'three.wav'})
        self.assertEqual(self.bindings.assign(self.media, list(reversed(self.music)), 'one_to_one'),
                         {1: 'three.wav', 3: 'two.wav', 4: 'one.wav'})
        self.assertEqual(self.bindings.assign(self.media[:4], self.music, 'one_to_one'),
                         {1: 'one.wav', 3: 'two.wav'})


class TestMusicSettings(unittest.TestCase):
    def test_validation_and_persistence(self):
        rule = MusicSettings(enabled=True, mode='random', original_volume=75, music_volume=0)
        rule.validate()
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'music.ini')
            preferences = MusicPreferences(QSettings(path, QSettings.IniFormat))
            preferences.save(rule)
            self.assertEqual(MusicPreferences(QSettings(path, QSettings.IniFormat)).load(), rule)
            self.assertEqual(set(preferences.settings.allKeys()), {'rule'})
        for values in ({'enabled': 'yes'}, {'mode': 'bad'}, {'original_volume': -1},
                       {'music_volume': 101}, {'music_volume': float('nan')}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                replace(rule, **values).validate()


class TestBackgroundMusicAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.root = Path(cls.directory.name) / '音乐 素材'
        cls.root.mkdir()
        cls.short = cls.root / '短音乐.wav'
        cls.long = cls.root / '长音乐.wav'
        cls.loud = cls.root / '右声道.wav'
        for path, duration, amplitude, stereo in (
                (cls.short, 0.15, 0.2, False), (cls.long, 0.8, 0.2, False),
                (cls.loud, 0.8, 0.9, True)):
            with tone(880, amplitude, duration, stereo) as audio:
                audio.write_audiofile(str(path), codec='pcm_s16le', logger=None)
        cls.source = cls.root / '原声.mp4'
        cls.silent = cls.root / '无原声.mp4'
        with tone(440, 0.2, 0.4) as audio, ColorClip((160, 96), (20, 50, 90), duration=0.4) as clip:
            clip.with_audio(audio).write_videofile(
                str(cls.source), fps=10, codec='libx264', audio_codec='aac',
                temp_audiofile=str(cls.root / 'source-audio.m4a'), logger=None)
            clip.write_videofile(str(cls.silent), fps=10, codec='libx264', audio=False, logger=None)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_validation_rejects_missing_unsupported_corrupt_and_invalid_duration(self):
        self.assertAlmostEqual(validate_audio_file(str(self.short)), 0.15, delta=0.03)
        corrupt = self.root / '损坏.wav'
        corrupt.write_bytes(b'not audio')
        for path in (self.root / 'missing.wav', self.source, corrupt):
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_audio_file(str(path))
        for duration in (0, -1, float('nan'), float('inf'), None):
            audio = MagicMock(duration=duration)
            audio.__enter__.return_value = audio
            with self.subTest(duration=duration), patch('core.music.AudioFileClip', return_value=audio), \
                    self.assertRaises(ValueError):
                validate_audio_file(str(self.short))

    def test_loop_trim_and_independent_mute_preserve_duration(self):
        for music in (self.short, self.long):
            with self.subTest(music=music), VideoFileClip(str(self.source)) as video, ExitStack() as resources:
                mixed = mix_video_audio(video, str(music), 0, 0.5, resources)
                self.assertAlmostEqual(mixed.duration, video.duration, delta=0.001)
                samples = sound_array(mixed)
                self.assertGreater(np.sqrt(np.mean(samples[int(len(samples) * 0.7):] ** 2)), 0.02)
                self.assertLess(float(np.max(np.abs(samples))), 0.15)
        with VideoFileClip(str(self.source)) as video, ExitStack() as resources:
            original = mix_video_audio(video, str(self.short), 0.5, 0, resources)
            times = np.arange(0.02, 0.03, 1 / 44100)
            np.testing.assert_allclose(original.get_frame(times), video.audio.get_frame(times) * 0.5,
                                       atol=1e-5)
        with VideoFileClip(str(self.silent)) as video, ExitStack() as resources:
            self.assertIsNone(mix_video_audio(video, str(self.short), 0, 0, resources))
            self.assertIsNotNone(mix_video_audio(video, str(self.short), 1, 0.2, resources))

    def test_peak_control_covers_right_channel_without_boosting_quiet_audio(self):
        with tone(880, 0.9, 0.4, stereo=True) as original, \
                ColorClip((160, 96), (0, 0, 0), duration=0.4) as silent, ExitStack() as resources:
            video = silent.with_audio(original)
            mixed = mix_video_audio(video, str(self.loud), 1, 1, resources)
            samples = sound_array(mixed)
            self.assertLessEqual(float(np.max(np.abs(samples))), 0.981)
            self.assertGreater(float(np.max(np.abs(samples[:, 1]))), 0.85)
        with VideoFileClip(str(self.silent)) as video, ExitStack() as resources:
            mixed = mix_video_audio(video, str(self.long), 0, 0.1, resources)
            self.assertLess(float(np.max(np.abs(sound_array(mixed)))), 0.03)

    def test_actual_video_exports_music_silence_and_unchanged_original_audio(self):
        style = TextStyle('', 16, (255, 255, 255))
        for name, music, original_volume, music_volume, has_audio in (
                ('loop', str(self.short), 0, 0.5, True),
                ('trim', str(self.long), 0, 0.5, True),
                ('mute', str(self.short), 0, 0, False),
                ('original', None, 1, 0.2, True)):
            output = self.root / f'输出 {name}.mp4'
            with self.subTest(name=name):
                VideoProcessor.add_text_to_video(str(self.source), '', style, (0, 0), str(output),
                                                 music, original_volume, music_volume)
                with VideoFileClip(str(output)) as result:
                    self.assertAlmostEqual(result.duration, 0.4, delta=0.06)
                    self.assertEqual(result.audio is not None, has_audio)
                    if has_audio:
                        samples = sound_array(result.audio)
                        self.assertGreater(float(np.sqrt(np.mean(samples ** 2))), 0.02)
                        self.assertLess(float(np.max(np.abs(samples))), 0.99)
            output.unlink(missing_ok=True)

    def test_missing_music_cleans_failed_outputs_and_releases_video_slot(self):
        style = TextStyle('', 16, (255, 255, 255))
        for execute, label in ((TaskManager.execute_tasks, 'serial'),
                               (TaskManagerMT.execute_tasks_parallel, 'parallel')):
            task = Task(str(self.source), '', style, (0, 0), 'failed.mp4',
                        music_path=str(self.root / 'expired.wav'))
            output = self.root / label
            failures = []
            result = execute([task], str(output), task_callback=lambda *args: failures.append(args))
            self.assertEqual(result, [])
            self.assertFalse(failures[0][1])
            self.assertFalse((output / task.output_name).exists())
        output = self.root / 'after-failure.mp4'
        VideoProcessor.add_text_to_video(str(self.source), '', style, (0, 0), str(output))
        self.assertTrue(output.exists())
        output.unlink()


if __name__ == '__main__':
    unittest.main()
