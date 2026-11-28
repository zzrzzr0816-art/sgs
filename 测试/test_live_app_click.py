"""控制台预览取点缩放与 UI 回退开关的离线用例（不创建窗口）。"""
import inspect

import pytest

import 屏幕桥接.live_app as live_app


def test_canvas_mapping_matches_preview_scale():
    for scale in (0.5, 0.82, 1.0):
        client = live_app._canvas_point_to_client(135.0, 241.0, scale)
        assert client == (int(round(135.0 / scale)), int(round(241.0 / scale)))


def test_canvas_mapping_uses_canvas_origin_not_event_offset():
    # A scrolled canvas passes absolute canvas coords; the helper must only
    # divide by scale (the image is drawn at canvas origin).
    assert live_app._canvas_point_to_client(0.0, 0.0, 0.5) == (0, 0)
    assert live_app._canvas_point_to_client(215.0, 197.0, 0.5) == (430, 394)


def test_canvas_mapping_rejects_invalid_scale():
    with pytest.raises(ValueError):
        live_app._canvas_point_to_client(10, 10, 0)
    with pytest.raises(ValueError):
        live_app._canvas_point_to_client(10, 10, -1)


def test_ui_fallback_is_opt_in_by_default():
    signature = inspect.signature(live_app.LiveConsole.__init__)
    assert signature.parameters['ui_fallback'].default is False


def test_cli_exposes_ui_fallback_and_forwards_it():
    source = inspect.getsource(live_app.main)
    assert "'--ui-fallback'" in source
    assert 'ui_fallback=args.ui_fallback' in source


def test_auto_click_defaults_stay_off():
    source = inspect.getsource(live_app.LiveConsole.__init__)
    assert 'auto_mode = tk.BooleanVar(value=False)' in source
    # The one-click button is only a command; it must not turn auto on at start.
    assert 'self.runner.set_auto(True)' not in inspect.getsource(live_app.LiveConsole.__init__)


# ---- continuous-frame capture switch ------------------------------------

def test_frame_policy_console_defaults_stay_periodic():
    signature = inspect.signature(live_app.LiveConsole.__init__)
    assert signature.parameters['frame_policy'].default == 'periodic'
    assert signature.parameters['max_saved_frames'].default == 3000


def test_cli_exposes_frame_saving_options_and_forwards_them():
    source = inspect.getsource(live_app.main)
    assert "'--save-frames'" in source
    assert "'--max-saved-frames'" in source
    assert 'frame_policy=args.save_frames' in source
    assert 'max_saved_frames=args.max_saved_frames' in source


def test_console_menu_offers_three_frame_policies():
    source = inspect.getsource(live_app.LiveConsole._toolbar)
    assert '帧保存策略' in source
    for value in ("'periodic'", "'all'", "'match'", "'off'"):
        assert value in source


def test_toggle_frame_policy_applies_to_running_runner():
    import types

    class _Var:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

    console = live_app.LiveConsole.__new__(live_app.LiveConsole)
    notes = []
    console.note = notes.append
    console.max_saved_frames = 3000
    console.runner = types.SimpleNamespace(frame_policy='periodic')
    console.frame_policy_mode = _Var('all')
    console.toggle_frame_policy()
    assert console.runner.frame_policy == 'all'
    assert notes and '连续帧' in notes[-1]
    console.frame_policy_mode = _Var('off')
    console.toggle_frame_policy()
    assert console.runner.frame_policy == 'off'
