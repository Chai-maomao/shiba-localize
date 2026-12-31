"""Test publication with empty fixtures. No user account changes or elevation."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from output_stage import output_stage


class OutputStage(unittest.TestCase):
    def test_keep_completed_outputs_and_clean_partial_work(self):
        with TemporaryDirectory() as tmp:
            job = Path(tmp)
            with self.assertRaisesRegex(ValueError, "stop"):
                with output_stage(job) as stage:
                    self.assertEqual(stage.parent, job)
                    (stage / "book").mkdir()
                    (stage / "book/人物.md").touch()
                    (stage / "book").rename(job / "A")
                    (stage / "partial").touch()
                    raise ValueError("stop")
            self.assertEqual(list(job.iterdir()), [job / "A"])
            self.assertTrue((job / "A/人物.md").is_file())

    def test_collision_does_not_reuse_or_remove_an_existing_directory(self):
        with TemporaryDirectory() as tmp, patch("output_stage.uuid4") as token:
            token.return_value.hex = "a" * 32
            with output_stage(tmp) as first:
                (first / "existing").touch()
                with self.assertRaises(FileExistsError):
                    with output_stage(tmp):
                        self.fail("unexpected reuse")
                self.assertTrue((first / "existing").is_file())

    @unittest.skipUnless(os.name == "nt", "NTFS inheritance")
    def test_published_directories_and_files_inherit_job_access(self):
        # Add a marker permission only for the current user on a disposable directory.
        # An 0700 temp directory drops this inherited entry even if the owner can read.
        shell = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
        with TemporaryDirectory() as tmp:
            job = Path(tmp)

            def run(command):
                subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                                "$ErrorActionPreference='Stop';"
                                "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User;" + command],
                               cwd=job, check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)

            run("icacls.exe . /grant ('*'+$sid.Value+':(OI)(CI)M') | Out-Null; exit $LASTEXITCODE")
            with output_stage(job) as stage:
                (stage / "pages").mkdir()
                (stage / "pages/001.jpg").touch()
                (stage / "proof.html").touch()
                (stage / "pages").rename(job / "pages")
                (stage / "proof.html").rename(job / "proof.html")
            run("foreach($file in 'pages','pages/001.jpg','proof.html'){"
                "$acl=if([IO.Directory]::Exists($file)){[IO.Directory]::GetAccessControl($file)}"
                "else{[IO.File]::GetAccessControl($file)};"
                "$rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]);"
                "if(!($rules | Where-Object { $_.IdentityReference -eq $sid -and $_.IsInherited })){throw $file}}")
