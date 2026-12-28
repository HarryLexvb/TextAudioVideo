"""Automated/queue output layout: output_root/input_folder.name/ (Fase Objetivo 2)."""
import pytest

from text_audio_video.infrastructure.filesystem import resolve_automated_output_directory, unique_output_path


def test_case1_basic_folder_name_grouping(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"
    input_folder.mkdir(parents=True)

    result = resolve_automated_output_directory(output_root, input_folder)

    assert result == output_root / "ProyectoA"
    assert result.is_dir()


def test_case2_multiple_folders_each_get_their_own_directory(tmp_path):
    output_root = tmp_path / "Output"
    names = ["ProyectoA", "ProyectoB", "ProyectoC"]
    results = [resolve_automated_output_directory(output_root, tmp_path / "Input" / n) for n in names]

    assert [r.name for r in results] == names
    assert len({r for r in results}) == 3  # all distinct
    for r in results:
        assert r.parent == output_root


def test_case3_spaces_and_unicode_preserved(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "Mi Proyecto Ñ 01"

    result = resolve_automated_output_directory(output_root, input_folder)

    assert result.name == "Mi Proyecto Ñ 01"


def test_case4_existing_destination_is_reused_not_suffixed(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"
    existing = output_root / "ProyectoA"
    existing.mkdir(parents=True)
    (existing / "video_001.mp4").write_bytes(b"fixture")

    result = resolve_automated_output_directory(output_root, input_folder)

    assert result == existing
    assert (result / "video_001.mp4").exists()  # untouched, not renamed/moved


def test_case5_video_collision_inside_folder_directory_never_overwrites(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"
    folder_dir = resolve_automated_output_directory(output_root, input_folder)
    (folder_dir / "video.mp4").write_bytes(b"existing")

    reserved = set()
    new_path = unique_output_path(folder_dir, "video", reserved)

    assert new_path == folder_dir / "video__2.mp4"
    assert (folder_dir / "video.mp4").read_bytes() == b"existing"  # never overwritten


def test_case6_retry_resolves_to_the_same_directory(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"

    first_attempt = resolve_automated_output_directory(output_root, input_folder)
    (first_attempt / "video_001.mp4").write_bytes(b"completed before failure")
    retry_attempt = resolve_automated_output_directory(output_root, input_folder)

    assert retry_attempt == first_attempt
    assert (retry_attempt / "video_001.mp4").exists()  # Case 7: partial success survives retry


def test_case7_partial_failure_keeps_completed_outputs_directory_intact(tmp_path):
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"
    folder_dir = resolve_automated_output_directory(output_root, input_folder)
    (folder_dir / "video_001.mp4").write_bytes(b"completed")

    # A later call for the same folder (e.g. after a partial failure) must not touch
    # files already produced.
    resolve_automated_output_directory(output_root, input_folder)

    assert (folder_dir / "video_001.mp4").read_bytes() == b"completed"


def test_folder_name_collision_across_different_parents_reuses_same_output_subdirectory(tmp_path):
    """C:\\ClienteA\\Proyecto and D:\\ClienteB\\Proyecto both have folder.name == 'Proyecto':
    by design (per product requirement) both resolve to the same output subdirectory.
    Individual video files are still protected from overwrite by unique_output_path."""
    output_root = tmp_path / "Output"
    folder_a = tmp_path / "ClienteA" / "Proyecto"
    folder_b = tmp_path / "ClienteB" / "Proyecto"

    dir_a = resolve_automated_output_directory(output_root, folder_a)
    reserved = set()
    video_from_a = unique_output_path(dir_a, "video", reserved)
    video_from_a.write_bytes(b"from client A")

    dir_b = resolve_automated_output_directory(output_root, folder_b)
    video_from_b = unique_output_path(dir_b, "video", set())  # separate batch/call -> fresh reserved set

    assert dir_a == dir_b  # same output subdirectory, by design
    assert video_from_b == dir_a / "video__2.mp4"  # never overwrites client A's file
    assert video_from_a.read_bytes() == b"from client A"


def test_empty_or_dot_folder_name_rejected(tmp_path):
    from pathlib import Path
    output_root = tmp_path / "Output"
    # An unresolved path whose final component is literally ".." (defensive guard;
    # a real, resolved input_folder -- as produced by validate_and_prepare_folder --
    # can never end this way, but callers should not be able to escape output_root
    # even if a raw/unresolved Path were passed in).
    with pytest.raises(ValueError):
        resolve_automated_output_directory(output_root, Path("SomeInput") / "..")


def test_reused_existing_real_directory_still_accepted(tmp_path):
    """Normal-behavior regression: re-running against a real, pre-existing output
    subdirectory (from a prior run) must keep working exactly as before -- only
    reparse points (junctions/symlinks) planted at that path are now rejected."""
    output_root = tmp_path / "Output"
    input_folder = tmp_path / "Input" / "ProyectoA"
    input_folder.mkdir(parents=True)

    first = resolve_automated_output_directory(output_root, input_folder)
    (first / "existing_video.mp4").write_bytes(b"from a previous run")

    second = resolve_automated_output_directory(output_root, input_folder)

    assert second == first
    assert (second / "existing_video.mp4").read_bytes() == b"from a previous run"


def test_junction_planted_between_check_and_mkdir_is_rejected(tmp_path):
    """Security regression for the TOCTOU containment escape (CWE-367):
    resolve_automated_output_directory's containment check runs before the
    directory exists, then mkdir(exist_ok=True) is what actually creates/accepts
    it. An attacker (same-user, e.g. a second process) who plants a junction at
    exactly output_root/<name> in that window used to have it silently accepted
    -- `is_dir()` follows reparse points -- and every file the caller then wrote
    under the returned path physically landed at the junction's target, fully
    outside output_root. Confirmed exploitable pre-fix with an unprivileged
    `mklink /J` (no admin/Developer Mode required) landing writes outside root.
    The fix stats the directory entry itself (`follow_symlinks=False`,
    `st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT`) right after mkdir and
    refuses to use it if it is a reparse point."""
    import subprocess
    from pathlib import Path
    from unittest import mock

    from text_audio_video.domain.errors import UserFacingError

    output_root = tmp_path / "Output"
    output_root.mkdir()
    outside_secret = tmp_path / "OutsideSecret"
    outside_secret.mkdir()
    input_folder = tmp_path / "Input" / "ProyectoA"
    input_folder.mkdir(parents=True)

    candidate_path = output_root / "ProyectoA"
    real_mkdir = Path.mkdir
    planted = {"done": False}

    def evil_mkdir(self, *args, **kwargs):
        if not planted["done"] and self == candidate_path and not self.exists():
            planted["done"] = True
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(self), str(outside_secret)],
                check=True, capture_output=True,
            )
        return real_mkdir(self, *args, **kwargs)

    with mock.patch.object(Path, "mkdir", evil_mkdir):
        with pytest.raises(UserFacingError) as excinfo:
            resolve_automated_output_directory(output_root, input_folder)

    assert planted["done"], "test setup failed to win the simulated race"
    assert excinfo.value.code == "OUTPUT_FOLDER_OUTSIDE_ROOT"
    # Nothing should have been written into (or through) the planted junction.
    assert list(outside_secret.iterdir()) == []
