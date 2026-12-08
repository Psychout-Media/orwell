"""Guard for the /tmp leak: the FE suite runs under a private per-process TMPDIR that is removed at exit (conftest.py)."""
import os
import tempfile


def test_tempdir_is_the_private_per_run_dir():
    assert os.path.basename(tempfile.gettempdir()).startswith("orwell-run-")
    d = tempfile.mkdtemp(prefix="orwell-leaky-test-")
    assert os.path.dirname(d) == tempfile.gettempdir()


def test_a_worker_folder_sits_beside_the_controllers_not_inside_it():
    import _run_tmp

    assert _run_tmp.base_for("/base/orwell-run-parent") == "/base"
    assert _run_tmp.base_for("/base") == "/base"
    assert not os.path.basename(os.path.dirname(tempfile.gettempdir())).startswith("orwell-run-")
