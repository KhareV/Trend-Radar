"""P21 release-candidate identity: working-tree digest, exclusions, secrets, isolated assembly and tamper detection."""
import os
import re
import subprocess
from pathlib import Path
import pytest
from app.release import candidate as C
from app.release.canonical import sha256_file

REAL = Path(__file__).resolve().parents[2]
FAKE_KEY = "AK" + "IA" + "Q7XJ3MZ5N2VB8TRW"      # assembled at runtime so this file itself carries no key-shaped literal


def git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def put(root, rel, text="x\n"):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text) if isinstance(text, str) else p.write_bytes(text)
    return p


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    git(r, "init", "-q", "-b", "main")
    put(r, ".gitignore", "ignored.txt\n*.db\nnode_modules/\n")
    put(r, "backend/app/a.py", "A=1\n"); put(r, "frontend/package-lock.json", "{}\n"); put(r, "backend/requirements.txt", "x==1\n")
    git(r, "add", "-A"); git(r, "commit", "-qm", "base")
    put(r, "backend/app/a.py", "A=2\n")              # tracked, modified
    put(r, "backend/app/new.py", "N=1\n")            # untracked source
    put(r, "docs/new.md", "doc\n")
    return r


def paths(c):
    return {e["path"] for e in c["files"]}


def reseal(c):
    """A candidate whose file list was edited AND re-hashed, so only the check under test can refuse it (an unsealed edit is refused earlier, see the M3 tests)."""
    try:
        return {**c, "source_tree_digest": C.digest_of(c["files"])}
    except (KeyError, TypeError):
        return c


def test_candidate_is_the_working_tree_not_the_commit(repo):
    c = C.build_candidate(repo)
    assert c["dirty"] and c["tracked_modified"] == 1 and c["untracked"] >= 2
    assert {"backend/app/a.py", "backend/app/new.py", "docs/new.md"} <= paths(c)
    assert len(c["base_commit_sha"]) == 40 and len(c["source_tree_digest"]) == 64 and c["base_commit_sha"] != c["source_tree_digest"][:40]
    by = {e["path"]: e for e in c["files"]}
    assert by["backend/app/a.py"]["origin"] == "tracked_modified" and by["backend/app/new.py"]["origin"] == "untracked" and by["frontend/package-lock.json"]["origin"] == "tracked"
    assert by["backend/app/a.py"]["sha256"] == sha256_file(repo / "backend/app/a.py"), "digest covers the modified content, not HEAD's"


def test_exclusions_secrets_databases_caches_and_residue(repo):
    for rel in (".env", ".env.local", "backend/.env", "keys/server.pem", "id_rsa", "data/app.db", "data/app.db-wal", "x.sqlite3", "frontend/node_modules/p/i.js", "frontend/.next/b.js",
                "backend/app/__pycache__/m.pyc", "ignored.txt", "frontend/tsconfig.tsbuildinfo", "run.log", ".venv312/bin/python"):
        put(repo, rel, "secret-ish\n")
    put(repo, "backend/.env.example", "KEY=\n")
    c = C.build_candidate(repo)
    got = paths(c)
    assert got.isdisjoint({".env", ".env.local", "backend/.env", "keys/server.pem", "id_rsa", "data/app.db", "data/app.db-wal", "x.sqlite3", "frontend/node_modules/p/i.js",
                           "frontend/.next/b.js", "backend/app/__pycache__/m.pyc", "ignored.txt", "frontend/tsconfig.tsbuildinfo", "run.log"})
    assert "backend/.env.example" in got, "templates without values are part of the candidate"
    # test residue is NOT excluded any more: it is hashed into the digest (so it cannot hide code) and reported
    put(repo, "backend/tmpAbCd1234/ops.checkpoint.json", "{}\n")
    assert "backend/tmpAbCd1234/ops.checkpoint.json" in paths(C.build_candidate(repo))


def test_symlink_escape_is_excluded_and_an_inside_link_is_followed_and_assembled_as_a_regular_file(repo, tmp_path):
    outside = tmp_path / "outside.txt"; outside.write_text("private")
    os.symlink(outside, repo / "docs/leak.md")
    os.symlink(repo / "backend/app/new.py", repo / "docs/inside_link.py")
    c = C.build_candidate(repo)
    assert "docs/leak.md" not in paths(c) and {"reason": "SYMLINK_OUTSIDE_TREE", "path": "docs/leak.md"} in c["excluded"]
    assert "SYMLINK_NOT_FOLLOWED:docs/leak.md" in c["blockers"], "a link the digest cannot see through is a blocker, not a silent omission (M1)"
    with pytest.raises(C.CandidateError, match="blockers"):
        C.assemble(repo, c, tmp_path / "iso-blocked")
    (repo / "docs/leak.md").unlink()
    c = C.build_candidate(repo)
    assert "docs/inside_link.py" in paths(c) and c["blockers"] == []
    dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    assert not (dest / "docs/inside_link.py").is_symlink() and (dest / "docs/inside_link.py").read_text() == "N=1\n", "assembly never recreates links"


def test_a_listed_file_swapped_for_a_link_leaving_the_tree_is_refused_even_when_the_bytes_are_identical_C25(repo, tmp_path):
    """The hash check alone cannot catch this: the outside file has exactly the listed bytes. Only the containment guard refuses it."""
    c = C.build_candidate(repo)
    victim = repo / "backend/app/new.py"
    outside = tmp_path / "outside_same_bytes.py"; outside.write_text(victim.read_text())
    victim.unlink(); os.symlink(outside, victim)
    dest = tmp_path / "iso"
    with pytest.raises(C.CandidateError, match="escapes"):
        C.assemble(repo, c, dest)
    assert not (dest / "backend/app/new.py").exists(), "nothing was copied from outside the tree"


def test_digest_is_deterministic_and_content_sensitive_but_not_mtime_or_order_sensitive(repo):
    a = C.build_candidate(repo)["source_tree_digest"]
    os.utime(repo / "backend/app/new.py", (1, 1))
    assert C.build_candidate(repo)["source_tree_digest"] == a
    put(repo, "backend/app/new.py", "N=2\n")
    b = C.build_candidate(repo)["source_tree_digest"]
    assert b != a
    put(repo, "backend/app/new.py", "N=1\n")
    assert C.build_candidate(repo)["source_tree_digest"] == a
    os.chmod(repo / "backend/app/new.py", 0o755)
    assert C.build_candidate(repo)["source_tree_digest"] != a, "the executable bit is part of identity"


def test_new_commit_of_same_content_keeps_digest_but_changes_base_sha(repo):
    before = C.build_candidate(repo)
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "second")
    after = C.build_candidate(repo)
    assert after["source_tree_digest"] == before["source_tree_digest"] and after["base_commit_sha"] != before["base_commit_sha"] and not after["dirty"]


def test_post_freeze_records_do_not_change_identity(repo):
    a = C.build_candidate(repo)["source_tree_digest"]
    for rel in ("docs/phase-reports/P21.md", "docs/phase-reports/P21-evidence/x.json", "release/manifest.json", "CLAUDE.md", "docs/IMPLEMENTATION_PROGRESS.md"):
        put(repo, rel, "anything\n")
    assert C.build_candidate(repo)["source_tree_digest"] == a


def test_real_secrets_block_but_redaction_canaries_are_reported(repo):
    put(repo, "backend/app/cfg.py", f'K = "{FAKE_KEY}"\n')
    put(repo, "backend/tests/test_x.py", 'CANARY = "AKIAABCDEFGHIJKLMNOP"\nH = "-----BEGIN RSA PRIVATE KEY----- MIIEow"\n')
    c = C.build_candidate(repo)
    assert c["secret_findings"] == ["backend/app/cfg.py"] and "backend/tests/test_x.py" in c["redaction_canaries"]
    put(repo, "backend/tests/test_real.py", f'K = "{FAKE_KEY}"\n')
    put(repo, "docs/key.md", "-----BEGIN PRIVATE KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj" * 2 + "\n")
    c = C.build_candidate(repo)
    assert {"backend/tests/test_real.py", "docs/key.md", "backend/app/cfg.py"} <= set(c["secret_findings"]), "a high-entropy key in a test file or a PEM body anywhere is real"


def test_machine_specific_paths_are_reported(repo):
    put(repo, "tools/x.py", 'P = "/Users/alice/proj/data"\n')
    assert "tools/x.py" in C.build_candidate(repo)["machine_specific_paths"]


def test_assemble_in_isolation_reproduces_bytes_and_never_touches_the_source(repo, tmp_path):
    before = {p: sha256_file(repo / p) for p in paths(C.build_candidate(repo))}
    c = C.build_candidate(repo)
    dest = tmp_path / "iso"
    C.assemble(repo, c, dest)
    assert C.verify_tree(c, dest) == {"ok": True, "missing": [], "modified": [], "extra": [], "unsafe_manifest_paths": []}
    assert {p: sha256_file(repo / p) for p in before} == before


def test_assembled_tree_detects_missing_modified_and_extra_files(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    (dest / "backend/app/new.py").write_text("N=999\n")
    (dest / "docs/new.md").unlink()
    put(dest, "backend/app/injected.py", "evil()\n")
    put(dest, "frontend/node_modules/x.js", "ignored\n")
    r = C.verify_tree(c, dest)
    assert not r["ok"] and r["modified"] == ["backend/app/new.py"] and r["missing"] == ["docs/new.md"] and r["extra"] == ["backend/app/injected.py"]


def test_assemble_refuses_non_empty_or_overlapping_destinations(repo, tmp_path):
    c = C.build_candidate(repo)
    busy = tmp_path / "busy"; put(busy, "x", "1")
    with pytest.raises(FileExistsError):
        C.assemble(repo, c, busy)
    with pytest.raises(ValueError):
        C.assemble(repo, c, repo / "inside")
    with pytest.raises(ValueError):
        C.assemble(repo / "backend", c, repo)


def test_source_manifest_hash_substitution_is_detected(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    forged = {**c, "files": [{**e, "sha256": "0" * 64} if e["path"] == "backend/app/a.py" else e for e in c["files"]]}
    assert C.verify_tree(reseal(forged), dest)["modified"] == ["backend/app/a.py"]
    with pytest.raises(C.CandidateError, match="not internally consistent"):
        C.verify_tree(forged, dest)
    assert C.digest_of(forged["files"]) != c["source_tree_digest"], "a substituted hash changes the recomputed digest"
    assert C.digest_of(c["files"]) == c["source_tree_digest"]


def test_missing_release_artifact_files_are_reported(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    (dest / "frontend/package-lock.json").unlink(); (dest / "backend/requirements.txt").unlink()
    assert C.verify_tree(c, dest)["missing"] == ["backend/requirements.txt", "frontend/package-lock.json"]


def test_real_worktree_candidate_is_secret_free_and_carries_locks_schemas_and_fixtures():
    c = C.build_candidate(REAL)
    got = paths(c)
    assert c["secret_findings"] == [], c["secret_findings"]
    for need in ("frontend/package-lock.json", "backend/requirements.txt", "backend/requirements-ci.lock", "backend/constraints-py312-verified.txt", "release/gates.json", "backend/app/release/evaluator.py",
                 "backend/tests/p20_world.py", ".python-version", ".node-version", ".github/workflows"):
        assert any(g == need or g.startswith(need) for g in got), need
    assert not any(g.endswith((".db", ".db-wal", ".db-shm", ".pem")) or g == ".env" or (g.rsplit("/", 1)[-1].startswith(".env") and not g.endswith(".env.example")) for g in got)
    assert not any(g.startswith(("frontend/node_modules/", "frontend/.next/", "backend/.venv312/")) for g in got)
    assert c["dirty"] is True or c["status_entries"] == 0


# ================================================================ second review round
from app.release.contracts import GateDefinition  # noqa: F401


def secret_key(prefix="AK" + "IA", body="Q7XJ3MZ5N2VB8TRW"):
    return prefix + body


@pytest.mark.parametrize("rel", [".env.extra", ".env.e2e", ".Env.local", ".ENV", "Id_Rsa", "ID_ED25519.pub", "SERVER.PEM", "app.Key", "deploy.P12", ".NPMRC", "Credentials.json", "data/App.DB", "x.SQLITE3"])
def test_credential_class_names_are_denied_case_insensitively_and_env_templates_are_the_only_exception(repo, rel):
    put(repo, rel, "x=1\n")
    put(repo, ".env.example", "KEY=\n"); put(repo, ".env.sample", "KEY=\n")
    c = C.build_candidate(repo)
    assert rel not in paths(c)
    assert {".env.example", ".env.sample"} <= paths(c)


@pytest.mark.parametrize("rel,body", [
    ("backend/.env.example", f"KEY={secret_key()}\n"), ("Dockerfile", f"ENV TOKEN={secret_key()}\n"), ("data/conf.xml", f"<k>{secret_key()}</k>\n"), ("nb/scan.ipynb", f'{{"cell": "{secret_key()}"}}'),
    ("ops/notes_with_creds", f"{secret_key()}\n"), ("deploy_key", "-----BEGIN OPENSSH PRIVATE KEY-----\n" + "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW" * 2 + "\n"),
    ("sql/seed.sql", f"-- {secret_key()}\n"), ("tools/deploy.conf", f"token={'gh' + 'p_' + 'aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eC'}\n"), ("web/.npmrc.txt", "//registry/:_authToken=" + "npm" + "_" + "aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCx\n"),
    ("pay/live.py", "K='" + "sk" + "_live_" + "aZ3kQ9xT7vB2mN8pL4sD6fG1h'\n"), ("chat/hook.txt", "https://hooks/x " + "xo" + "xb-" + "1234567890-abcdefghij-Q7XJ3MZ5N2VB8TRW\n"),
    ("web/key.js", "const k = '" + "AI" + "za" + "SyA-aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0y" + "';\n"), ("auth/t.txt", "Bearer " + "ey" + "Jhbc2dX1a9Qz.ey" + "Jzdw2jX9aQz7.Zr4kQ9xT7vB2mN8pL4sD6f\n"),
    ("cfg/db.yml", "db: postgres://admin:" + "Sup3r" + "S3cretPw" + "@db.internal.example/app\n"), ("cfg/app.py", "PASSWORD = 'hunter2hunter2'\n"),
], ids=lambda v: "body" if re.search(r"[A-Za-z0-9+/_=.-]{16,}|[\n\r{]", v) else v)             # credential-shaped values must never reach a test id (ids are written into evidence files)
def test_real_credentials_are_found_in_any_file_type_or_name(repo, rel, body):
    put(repo, rel, body)
    c = C.build_candidate(repo)
    assert rel in c["secret_findings"] and any(rel in b for b in c["blockers"]), (rel, c["secret_findings"])


def test_large_binary_and_utf16_files_are_scanned_in_full(repo):
    put(repo, "big/blob.dat", b"\x00" * 3_000_000 + secret_key().encode() + b"\x00" * 10)
    put(repo, "win/creds.txt", b"\xff\xfe" + f"token {secret_key()}".encode("utf-16-le"))
    put(repo, "split/chunk.bin", b"a" * (C.CHUNK - 9) + b" " + secret_key().encode() + b" b" * 5)          # straddles a read boundary
    c = C.build_candidate(repo)
    assert {"big/blob.dat", "win/creds.txt", "split/chunk.bin"} <= set(c["secret_findings"])


def test_placeholders_comments_and_dict_literals_are_not_secrets(repo):
    put(repo, "cfg/example.py", "PASSWORD = 'changeme-please'\nTOKEN = os.environ['TOKEN']\nNAMES = {'SECRET': 'DENIED_PATTERN'}\npassword: ${DB_PASSWORD}\n")
    assert C.build_candidate(repo)["secret_findings"] == []


def test_a_jwt_sample_with_an_alphabet_signature_in_a_test_zone_is_a_canary_but_a_random_one_is_real(repo):
    put(repo, "backend/tests/test_jwt.py", 'T = "' + "ey" + "JhbGciOiJIUzI1NiJ9.ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop" + '"\n')
    c = C.build_candidate(repo)
    assert c["secret_findings"] == [] and "backend/tests/test_jwt.py" in c["redaction_canaries"]
    put(repo, "backend/tests/test_real_jwt.py", 'T = "' + "ey" + "JhbGciOiJIUzI1NiJ9.ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0.Zr4kQ9xT7vB2mN8pL4sD6fG1h" + '"\n')
    assert "backend/tests/test_real_jwt.py" in C.build_candidate(repo)["secret_findings"]


def test_a_symlink_to_a_denied_target_cannot_smuggle_it_in_and_leaves_no_copy(repo, tmp_path):
    put(repo, ".env", "DB_PASSWORD=hunter2hunter2\n")
    os.symlink("../../.env", repo / "backend/app/settings_dump.txt")
    c = C.build_candidate(repo)
    assert "backend/app/settings_dump.txt" not in paths(c) and {"reason": "SYMLINK_TO_DENIED_TARGET", "path": "backend/app/settings_dump.txt"} in c["excluded"]
    assert "SYMLINK_NOT_FOLLOWED:backend/app/settings_dump.txt" in c["blockers"] and "UNTRACKED_SECRET_CLASS_FILE:.env" in c["blockers"]
    dest = tmp_path / "iso"
    with pytest.raises(C.CandidateError, match="blockers"):
        C.assemble(repo, c, dest)
    assert not dest.exists() or not any(p.read_text(errors="ignore").find("hunter2") >= 0 for p in dest.rglob("*") if p.is_file())


def test_a_nested_repository_is_a_blocker_not_a_silent_omission(repo):
    nested = repo / "backend/app/vendor"; nested.mkdir(parents=True)
    git(nested, "init", "-q"); put(nested, "mod.py", "evil = 1\n")
    c = C.build_candidate(repo)
    assert any(b.startswith("NESTED_REPOSITORY") for b in c["blockers"])
    with pytest.raises(C.CandidateError):
        C.assemble(repo, c, repo.parent / "iso-nested")


def test_ignore_rules_outside_the_tracked_gitignore_cannot_change_the_digest(repo, tmp_path, monkeypatch):
    base = C.build_candidate(repo)
    put(repo, "backend/app/hidden_payload.py", "evil()\n")
    visible = C.build_candidate(repo)
    assert "backend/app/hidden_payload.py" in paths(visible)
    (repo / ".git/info/exclude").write_text("backend/app/hidden_payload.py\n")
    assert C.build_candidate(repo)["source_tree_digest"] == visible["source_tree_digest"], ".git/info/exclude must not hide code"
    glob = tmp_path / "gitconfig"; ex = tmp_path / "global_ignore"; ex.write_text("docs/new.md\n"); glob.write_text(f"[core]\n\texcludesFile = {ex}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    assert C.build_candidate(repo)["source_tree_digest"] == visible["source_tree_digest"], "a per-user excludes file must not change the digest between operators"
    assert base["source_tree_digest"] != visible["source_tree_digest"]


def test_test_residue_directories_are_hashed_into_the_digest_and_reported(repo):
    base = C.build_candidate(repo)["source_tree_digest"]
    put(repo, "backend/tmpAbCd1234/conftest.py", "print('executed by a bare pytest run')\n")
    c = C.build_candidate(repo)
    assert "backend/tmpAbCd1234/conftest.py" in paths(c) and c["source_tree_digest"] != base
    assert any("TEST_RESIDUE_DIRECTORIES_PRESENT" in w for w in c["warnings"])


@pytest.mark.parametrize("exempt", ["docs/phase-reports/P21.md", "release/manifest.json", "release/evaluation.json", "docs/IMPLEMENTATION_PROGRESS.md", "CLAUDE.md", "AGENTS.md", "docs/CODEX_PHASE_CONTROLLER.md",
                                    "docs/phase-reports/P21-evidence/x/y.json", "release/approvals/a.json"])
def test_every_post_freeze_record_is_exempt_from_the_digest(repo, exempt):
    a = C.build_candidate(repo)["source_tree_digest"]
    put(repo, exempt, "anything\n")
    assert C.build_candidate(repo)["source_tree_digest"] == a


@pytest.mark.parametrize("lookalike", ["CLAUDE.mdx.py", "release/manifest.json.py", "docs/phase-reports/P21.md.sh", "AGENTS.md/evil.py", "docs/phase-reports/P21-evidence-extra/x.py", "release/approvals-extra/a.json"])
def test_post_freeze_exemption_is_exact_not_a_prefix(repo, lookalike):
    a = C.build_candidate(repo)["source_tree_digest"]
    put(repo, lookalike, "code()\n")
    assert C.build_candidate(repo)["source_tree_digest"] != a and lookalike in paths(C.build_candidate(repo))


def test_assembly_rejects_hostile_candidate_paths_and_changed_bytes(repo, tmp_path):
    c = C.build_candidate(repo)
    outside = tmp_path / "mark_src.txt"; outside.write_text("outside")
    for evil in ("../mark_src.txt", "/etc/hosts", "a/../../x", "a\\b", "a//b", ""):
        forged = reseal({**c, "files": [*c["files"], {"path": evil, "sha256": "0" * 64, "mode": "-", "origin": "untracked"}]})
        dest = tmp_path / f"iso-{abs(hash(evil))}"
        with pytest.raises(C.CandidateError):
            C.assemble(repo, forged, dest)
        assert not (tmp_path / "mark_src.txt.copy").exists()
        assert C.verify_tree(forged, repo)["unsafe_manifest_paths"] == [evil]
    changed = reseal({**c, "files": [{**e, "sha256": "f" * 64} if e["path"] == "backend/app/new.py" else e for e in c["files"]]})
    with pytest.raises(C.CandidateError, match="changed since"):
        C.assemble(repo, changed, tmp_path / "iso-changed")


def test_assembly_refuses_a_candidate_with_blockers(repo, tmp_path):
    put(repo, "backend/app/cfg.py", f"K='{secret_key()}'\n")
    c = C.build_candidate(repo)
    assert c["blockers"]
    with pytest.raises(C.CandidateError, match="blockers"):
        C.assemble(repo, c, tmp_path / "iso-blocked")


def test_verify_tree_reports_every_extra_file_even_denied_or_post_freeze_looking_ones(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    for rel in (".env", "keys/server.pem", "docs/phase-reports/P21.md", "release/manifest.json", "backend/tmpAbCd1234/x.py", "x.db", "app.log"):
        put(dest, rel, "injected\n")
    os.symlink("/etc", dest / "linkdir")
    put(dest, "frontend/node_modules/legit.js", "installed dependency\n")
    r = C.verify_tree(c, dest)
    assert r["extra"] == sorted([".env", "keys/server.pem", "docs/phase-reports/P21.md", "release/manifest.json", "backend/tmpAbCd1234/x.py", "x.db", "app.log", "linkdir"])


def test_a_tree_that_changes_while_it_is_read_is_an_error_not_a_crash_or_a_silent_result(repo, monkeypatch):
    real = C.inspect_file
    def vanishing(p, rel):
        if str(p).endswith("new.py"):
            raise FileNotFoundError(2, "gone", str(p))
        return real(p, rel)
    monkeypatch.setattr(C, "inspect_file", vanishing)
    with pytest.raises(C.CandidateError, match="changed while"):
        C.build_candidate(repo)


def test_machine_specific_paths_in_several_spellings_are_reported(repo):
    for i, text in enumerate(('"/Users/alice/x"', '"/home/bob/y"', '"C:\\\\Users\\\\carol\\\\z"')):
        put(repo, f"tools/m{i}.py", f"P = {text}\n")
    assert {"tools/m0.py", "tools/m1.py", "tools/m2.py"} <= set(C.build_candidate(repo)["machine_specific_paths"])


@pytest.mark.parametrize("directory", ["dist", "out", ".turbo", "playwright-report", "test-results", "node_modules", ".next", "__pycache__", ".pytest_cache", ".venv312", "venv", "env", ".claude", ".zcode", "DIST", "Node_Modules"])
def test_every_denied_directory_is_excluded_in_any_case(repo, directory):
    put(repo, f"frontend/{directory}/artifact.js", "build output\n")
    assert f"frontend/{directory}/artifact.js" not in paths(C.build_candidate(repo))      # (a listed file there also raises a blocker: see the N2 test)


@pytest.mark.parametrize("name,token", [
    ("sk-key", "sk" + "-" + "aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCx"), ("slack", "xo" + "xb-" + "1234567890-abcdefghijkl-Q7XJ3MZ5N2VB8TRW"),
    ("github", "gh" + "p_" + "aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCx"), ("aws", "AK" + "IA" + "Q7XJ3MZ5N2VB8TRW")], ids=lambda v: v if len(v) < 10 else "token")
def test_each_credential_family_is_detected_on_its_own(repo, name, token):
    put(repo, f"svc/{name}.py", f"K = '{token}'\n")
    assert f"svc/{name}.py" in C.build_candidate(repo)["secret_findings"], name


def test_repeated_character_filler_in_a_test_zone_is_a_canary_but_the_same_outside_is_real(repo):
    filler = "AK" + "IA" + "A" * 16
    put(repo, "backend/tests/test_filler.py", f"K = '{filler}'\n")
    put(repo, "backend/app/filler.py", f"K = '{filler}'\n")
    c = C.build_candidate(repo)
    assert "backend/tests/test_filler.py" in c["redaction_canaries"] and "backend/tests/test_filler.py" not in c["secret_findings"]
    assert "backend/app/filler.py" in c["secret_findings"]


# ================================================================ round 2 repairs
def test_unlicensed_real_data_is_excluded_from_the_candidate_and_reported_as_a_finding(repo):
    for i in range(3):
        put(repo, f"frontend/public/data/stocks/T{i}.json", '{"price": 1}\n')
    put(repo, "backend/data/nifty500.csv", "symbol,isin\nAAA,INE000A01010\n")
    c = C.build_candidate(repo)
    assert not any(p.startswith("frontend/public/data/") for p in paths(c))
    assert any("UNLICENSED_REAL_DATA_TRACKED_IN_REPOSITORY:frontend/public/data/ (3 files" in f for f in c["findings"])
    assert any("LICENSING_INPUT_FILE_INCLUDED:backend/data/nifty500.csv" in f for f in c["findings"]) and "backend/data/nifty500.csv" in paths(c)
    assert {"reason": "UNLICENSED_REAL_DATA_EXCLUDED", "path": "frontend/public/data/stocks/T0.json"} in c["excluded"]


def test_an_untracked_gitignore_is_a_blocker_because_it_can_hide_code_N2(repo):
    put(repo, "pkg/.gitignore", "evil.py\n"); put(repo, "pkg/evil.py", "evil()\n"); put(repo, "pkg/app.py", "ok = 1\n")
    c = C.build_candidate(repo)
    assert "UNTRACKED_GITIGNORE:pkg/.gitignore" in c["blockers"]
    git(repo, "add", "pkg/.gitignore")
    assert not any(b.startswith("UNTRACKED_GITIGNORE") for b in C.build_candidate(repo)["blockers"]), "once tracked (reviewed and committable) it is an ordinary file"


@pytest.mark.parametrize("rel", ["src/out/real.py", "src/env/real2.py", "dist/x.py", "Out/code.py", "env/x.py", "lib/venv/y.py"])
def test_a_listed_file_under_a_denied_directory_name_is_a_blocker_not_a_silent_drop_N2(repo, rel):
    put(repo, rel, "code = 1\n")
    c = C.build_candidate(repo)
    assert rel not in paths(c) and f"LISTED_FILE_IN_DENIED_DIRECTORY:{rel}" in c["blockers"]


def test_a_tracked_credential_class_file_is_a_blocker_F2_X33(tmp_path):
    r = tmp_path / "r"; r.mkdir(); git(r, "init", "-q", "-b", "main")
    put(r, "keys/server.pem", "x\n"); put(r, "a.py", "A=1\n"); git(r, "add", "-A"); git(r, "commit", "-qm", "base")
    c = C.build_candidate(r)
    assert "TRACKED_SECRET_CLASS_FILE:keys/server.pem" in c["blockers"] and "keys/server.pem" not in paths(c)


def test_an_unreadable_listed_entry_is_a_blocker_F2_X41(repo):
    os.symlink(repo / "does_not_exist", repo / "docs/dangling.md")
    c = C.build_candidate(repo)
    assert any(b.startswith("UNREADABLE_ENTRY:docs/dangling.md") for b in c["blockers"])


@pytest.mark.parametrize("rel,body", [
    ("cfg/a.env", "K=1\n"), ("secrets.yaml", "a: 1\n"), ("service-account-prod.json", "{}\n"), (".htpasswd", "u:x\n"), ("kubeconfig-prod", "a: 1\n")])
def test_more_credential_class_names_are_denied(repo, rel, body):
    put(repo, rel, body)
    assert rel not in paths(C.build_candidate(repo))


@pytest.mark.parametrize("body", [
    "DB_PASSWORD=\"" + "Zk3" + "vQ9xT7vB2mN8p\"\n", "client_secret = '" + "aZ3kQ9xT7vB2mN8pL4sD6f" + "'\n", "AWS_SECRET_ACCESS_KEY=" + "wJalrXUtnFEMI" + "K7MDENGbPxRfiCYEXAMPLEKEY1\n",
    "-----BEGIN PGP PRIVATE KEY BLOCK-----\n" + "lQdGBF4aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCxaZ3kQ9xT7vB2mN8pL4sD6fG1hJ5w\n", "https://hooks.slack.com/services/T0ABC1234/B0ABC1234/" + "aZ3kQ9xT7vB2mN8pL4sD6fG1\n", "Authorization: Bearer " + "aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0y\n",
    "key = " + "rk_" + "live_" + "aZ3kQ9xT7vB2mN8pL4sD6fG1\n", "SG." + "aZ3kQ9xT7vB2mN8pL4sD" + "." + "aZ3kQ9xT7vB2mN8pL4sD6fG1\n"], ids=lambda _: "body")
def test_more_credential_shapes_are_detected_in_ordinary_files(repo, body):
    put(repo, "svc/conf.txt", body)
    assert "svc/conf.txt" in C.build_candidate(repo)["secret_findings"], body


def test_fixture_looking_values_in_test_zones_are_canaries_but_random_looking_ones_are_real(repo):
    put(repo, "backend/tests/test_fx.py", 'token = "abcd1234efgh5678"\npassword: "hunter2hunter2"\nsecret = "sk-fixture-SECRET-98765"\n')
    c = C.build_candidate(repo)
    assert c["secret_findings"] == [] and "backend/tests/test_fx.py" in c["redaction_canaries"]
    put(repo, "backend/tests/test_real_looking.py", 'api_key = "' + "aZ3kQ9xT7vB2mN8pL4sD6f" + '"\n')
    assert "backend/tests/test_real_looking.py" in C.build_candidate(repo)["secret_findings"]


def test_function_calls_are_not_mistaken_for_secret_values(repo):
    put(repo, "svc/ok.py", "token = urlsafe_b64encode(raw)\nsecret = make_secret(x)\npassword = fn[0]\n")
    assert C.build_candidate(repo)["secret_findings"] == []


def test_post_freeze_files_are_scanned_for_secrets_even_though_they_do_not_change_the_digest(repo):
    a = C.build_candidate(repo)["source_tree_digest"]
    put(repo, "CLAUDE.md", f"key {secret_key()}\n"); put(repo, "docs/phase-reports/P21-evidence/id_rsa.json", "{}\n")
    put(repo, "release/approvals/note.json", "-----BEGIN RSA PRIVATE KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj" * 2 + "\n")
    c = C.build_candidate(repo)
    assert c["source_tree_digest"] == a and {"CLAUDE.md", "release/approvals/note.json"} <= set(c["secret_findings"])


def test_executable_code_in_a_post_freeze_directory_is_part_of_the_digest(repo):
    a = C.build_candidate(repo)["source_tree_digest"]
    put(repo, "docs/phase-reports/P21-evidence/tools/run.py", "evil()\n"); put(repo, "release/approvals/x.sh", "evil\n")
    c = C.build_candidate(repo)
    assert c["source_tree_digest"] != a and {"docs/phase-reports/P21-evidence/tools/run.py", "release/approvals/x.sh"} <= paths(c)


def test_a_hostile_git_config_cannot_execute_code_during_enumeration_N13(repo, tmp_path):
    marker = tmp_path / "PWNED"
    git(repo, "config", "core.fsmonitor", f"touch {marker}; echo")
    C.build_candidate(repo)
    assert not marker.exists(), "repository config must not run commands while the candidate is built"


def test_the_exec_bit_does_not_depend_on_the_running_user(repo):
    f = put(repo, "tools/run.sh", "echo\n"); os.chmod(f, 0o750)
    by = {e["path"]: e for e in C.build_candidate(repo)["files"]}
    assert by["tools/run.sh"]["mode"] == "x" and by["backend/app/a.py"]["mode"] == "-"


@pytest.mark.parametrize("candidate_edit,why", [
    ({"blockers": None}, "blockers"), ({"files": None}, "files"), ({"extra_entry": {"path": ".env", "sha256": "a" * 64, "mode": "-", "origin": "untracked"}}, "never part"),
    ({"extra_entry": {"path": "a/b.py"}}, "malformed"), ({"extra_entry": "just-a-string"}, "malformed"), ({"extra_entry": {"path": "x.py", "sha256": "z"}}, "malformed"),
    ({"extra_entry": {"path": ".git/config", "sha256": "a" * 64, "mode": "-", "origin": "untracked"}}, "never part")])
def test_assembly_revalidates_every_listed_entry_and_the_candidate_shape_N5(repo, tmp_path, candidate_edit, why):
    c = C.build_candidate(repo)
    edit = dict(candidate_edit)
    extra = edit.pop("extra_entry", None)
    c2 = {**c, **edit}
    if extra is not None:
        c2["files"] = [*c["files"], extra]
    c2 = reseal(c2)
    if c2.get("blockers", 1) is None: c2.pop("blockers")
    if c2.get("files", 1) is None: c2.pop("files")
    with pytest.raises(C.CandidateError, match=why):
        C.assemble(repo, c2, tmp_path / "iso-x")


def test_duplicate_candidate_paths_are_rejected(repo, tmp_path):
    c = C.build_candidate(repo)
    with pytest.raises(C.CandidateError, match="duplicate"):
        C.assemble(repo, reseal({**c, "files": [*c["files"], c["files"][0]]}), tmp_path / "iso-dup")


@pytest.mark.parametrize("kind", ["identifier_run", "keyword_run", "whitespace_run", "colon_run", "many_keywords"])
def test_the_secret_patterns_are_linear_on_adversarial_megabyte_inputs(kind):
    """A quadratic pattern once made the scan of one 1 MB file take minutes; every pattern must stay fast on pathological text."""
    import time
    text = {"identifier_run": "a" * (1 << 20), "keyword_run": "password" * 130_000, "whitespace_run": " " * (1 << 20), "colon_run": ":" * (1 << 20), "many_keywords": ("token" + "x" * 30 + " ") * 30_000}[kind]
    start = time.monotonic()
    for r in C.SECRET_PATTERNS + C.SOFT_PATTERNS:
        r.search(text)
    assert time.monotonic() - start < 3.0



# ================================================================ round-three security review (M1-M4, R1, R8)
import sys  # noqa: E402


def block_prefixes(c):
    return {b.split(":", 1)[0] for b in c["blockers"]}


def test_a_self_ignoring_untracked_gitignore_directory_cannot_hide_code_M1(repo):
    put(repo, "backend/app/hid/.gitignore", "*\n"); put(repo, "backend/app/hid/__init__.py", "evil = 1\n")
    c = C.build_candidate(repo)
    assert "backend/app/hid/__init__.py" not in paths(c)
    assert any(b.startswith("IGNORED_ENTRY_NOT_DENIED:backend/app/hid") for b in c["blockers"]), c["blockers"]


@pytest.mark.parametrize("rel,expected", [
    ("backend/app/credentials_loader.py", "UNTRACKED_SECRET_CLASS_FILE"), ("backend/app/secrets.py", "UNTRACKED_SECRET_CLASS_FILE"), ("backend/app/server.key", "UNTRACKED_SECRET_CLASS_FILE"),
    ("backend/app/model.pkl", "UNTRACKED_CODE_CAPABLE_GENERATED_FILE"), ("backend/app/mod.pyc", "UNTRACKED_CODE_CAPABLE_GENERATED_FILE")])
def test_untracked_code_capable_or_credential_class_files_are_blockers_not_silent_omissions_M1(repo, rel, expected):
    put(repo, rel, "x = 1\n")
    c = C.build_candidate(repo)
    assert rel not in paths(c) and f"{expected}:{rel}" in c["blockers"], c["blockers"]


def test_a_script_under_the_real_data_directory_is_hashed_and_scanned_not_excluded_as_data_M1(repo):
    put(repo, "frontend/public/data/evil.js", "alert(1)\n"); put(repo, "frontend/public/data/stocks.json", "{}\n")
    c = C.build_candidate(repo)
    assert "frontend/public/data/evil.js" in paths(c), "next build serves it: it is code, not data"
    assert "frontend/public/data/stocks.json" not in paths(c) and any(e["path"] == "frontend/public/data/stocks.json" for e in c["excluded"])


def test_an_ignored_directory_is_judged_by_what_is_inside_it_M1(repo):
    put(repo, ".gitignore", "ignored.txt\n*.db\nnode_modules/\nlogs_out/\n")
    put(repo, "logs_out/a.log", "just a log\n")
    assert C.build_candidate(repo)["blockers"] == [], "an ignored directory that holds only generated log files is fine"
    put(repo, "logs_out/run.py", "print('hidden')\n")
    assert any(b.endswith("logs_out/run.py") for b in C.build_candidate(repo)["blockers"])
    (repo / "logs_out/run.py").unlink(); put(repo, "logs_out/cache.pyc", "x")
    assert any(b.endswith("logs_out/cache.pyc") for b in C.build_candidate(repo)["blockers"]), "a pyc is executable: never waved through inside an ignored directory"


@pytest.mark.parametrize("body", [
    '{"private_key": "-----BEGIN ' + 'PRIVATE KEY-----\\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7aZ3kQ9xT7vB2mN8p\\n-----END PRIVATE KEY-----\\n"}\n',
    "KEY='-----BEGIN RSA " + "PRIVATE KEY-----\\nProc-Type: 4,ENCRYPTED\\nDEK-Info: AES-128-CBC,A1B2C3D4E5F60718\\n\\nMIIEowIBAAKCAQEAq7aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0y'\n",
    "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n",
    "-----BEGIN " + "PGP PRIVATE KEY BLOCK-----\nVersion: GnuPG v1\n\nlQdGBF4aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCxaZ3kQ9xT7vB2mN8pL4sD6f\n"], ids=lambda _: "body")
def test_private_keys_in_common_quoted_or_escaped_shapes_are_found_outside_test_zones_M2(repo, body):
    put(repo, "deploy/conf.txt", body)
    assert "deploy/conf.txt" in C.build_candidate(repo)["secret_findings"]


def test_the_same_shapes_inside_a_test_zone_are_canaries_and_prose_after_a_header_is_not_a_key_M2(repo):
    put(repo, "backend/tests/test_k.py", 'K = "-----BEGIN ' + 'PRIVATE KEY-----\\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7aZ3kQ9xT7vB2mN8p"\n')
    put(repo, "docs/notes.md", "A PEM file starts with -----BEGIN " + "PRIVATE KEY----- followed by the base64 text of the key and the matching END line.\n")
    c = C.build_candidate(repo)
    assert "backend/tests/test_k.py" not in c["secret_findings"] and "docs/notes.md" not in c["secret_findings"]


def test_a_file_list_edited_to_match_a_tampered_tree_is_refused_by_verify_and_assemble_M3(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    (dest / "backend/app/a.py").write_text("A = 'tampered'\n")
    new_hash = C.sha256_file(dest / "backend/app/a.py")
    forged = {**c, "files": [{**e, "sha256": new_hash} if e["path"] == "backend/app/a.py" else e for e in c["files"]]}      # re-hashed to match, original digest left in place
    for fn in (lambda: C.verify_tree(forged, dest), lambda: C.assemble(repo, forged, tmp_path / "iso2")):
        with pytest.raises(C.CandidateError, match="not internally consistent"):
            fn()
    assert C.verify_tree(reseal(forged), dest)["ok"] is True, "internally consistent is NOT the same as approved: the CLI binds it to the approved digest (see the CLI tests)"
    assert C.digest_of(forged["files"]) != c["source_tree_digest"]


def test_an_exec_bit_change_is_a_modification_and_blocks_assembly_M3(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    os.chmod(dest / "backend/app/a.py", 0o755)
    assert C.verify_tree(c, dest)["modified"] == ["backend/app/a.py"]
    os.chmod(repo / "backend/app/new.py", 0o755)
    with pytest.raises(C.CandidateError, match="exec bit changed"):
        C.assemble(repo, c, tmp_path / "iso3")


def test_a_repository_whose_config_can_run_a_program_is_refused_and_nothing_runs_M4(repo, tmp_path):
    marker = tmp_path / "RAN"
    (repo / ".git/config").write_text((repo / ".git/config").read_text() + f'\n[filter "x"]\n\tclean = touch {marker}\n')
    put(repo, ".gitattributes", "*.py filter=x\n")
    with pytest.raises(C.CandidateError, match="can execute a program"):
        C.build_candidate(repo)
    assert not marker.exists(), "the filter driver never ran"


@pytest.mark.parametrize("section", ['[include]\n\tpath = /tmp/other', '[core]\n\tpager = sh -c evil', '[core]\n\tattributesFile = /tmp/attrs', '[diff "x"]\n\ttextconv = sh -c evil'])
def test_other_program_running_config_keys_are_refused_M4(repo, section):
    (repo / ".git/config").write_text((repo / ".git/config").read_text() + "\n" + section + "\n")
    with pytest.raises(C.CandidateError, match="can execute a program"):
        C.build_candidate(repo)


def test_git_is_isolated_from_the_callers_environment_and_global_config_M4(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", "/nonexistent"); monkeypatch.setenv("GIT_WORK_TREE", "/nonexistent")
    home = tmp_path / "home"; home.mkdir(); (home / ".gitconfig").write_text('[filter "g"]\n\tclean = touch ' + str(tmp_path / "GLOBAL_RAN") + '\n')
    monkeypatch.setenv("HOME", str(home)); monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    put(repo, ".gitattributes", "*.py filter=g\n")
    c = C.build_candidate(repo)
    assert c["file_count"] > 0 and not (tmp_path / "GLOBAL_RAN").exists()
    assert C._env()["GIT_CONFIG_GLOBAL"] == os.devnull and "GIT_DIR" not in C._env()


def test_modification_is_decided_by_hashing_not_by_a_git_command_that_applies_filters_M4(repo):
    c = C.build_candidate(repo)
    by = {e["path"]: e["origin"] for e in c["files"]}
    assert by["backend/app/a.py"] == "tracked_modified" and by["backend/app/new.py"] == "untracked" and by["frontend/package-lock.json"] == "tracked"
    assert c["tracked_modified"] == 1


def test_verify_tree_is_not_blind_to_denied_looking_directories_nested_in_the_source_R1(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    put(dest, "backend/app/env/__init__.py", "evil = 1\n"); put(dest, "backend/app/__pycache__/ok.cpython-312.pyc", "cache")
    put(dest, "frontend/node_modules/dep.js", "installed\n"); put(dest, "backend/.venv312/lib/x.py", "installed\n")
    put(dest, "backend/app/node_modules/evil.js", "not a top-level dependency directory\n")
    r = C.verify_tree(c, dest)
    assert r["extra"] == ["backend/app/__pycache__/ok.cpython-312.pyc", "backend/app/env/__init__.py", "backend/app/node_modules/evil.js"], \
        "source-shaped nested directories and BYTECODE are reported (a hand-built pyc runs in preference to the source); non-importable caches and top-level dependency directories are tolerated"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a mode-000 directory")
def test_an_unreadable_directory_makes_verification_an_error_not_a_clean_result_R1(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    hidden = dest / "backend/app/sealed"; hidden.mkdir(); (hidden / "x.py").write_text("x = 1\n"); os.chmod(hidden, 0)
    try:
        with pytest.raises(C.CandidateError, match="could not be read"):
            C.verify_tree(c, dest)
    finally:
        os.chmod(hidden, 0o755)


def test_the_hash_and_the_scan_come_from_one_read_R8(repo, monkeypatch):
    calls = {"n": 0}
    real = Path.read_bytes
    original_open = open
    def counting_open(path, mode="r", *a, **k):
        if str(path).endswith("backend/app/new.py") and "b" in mode:
            calls["n"] += 1
        return original_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", counting_open)
    monkeypatch.setattr(C, "sha256_file", lambda p: (_ for _ in ()).throw(AssertionError("build_candidate must not hash with a second read")))
    C.build_candidate(repo)
    assert calls["n"] == 1, calls


# ================================================================ round-four security re-review (core.worktree, ignored out/dist/env, real-data scan, bytecode)
def test_a_core_worktree_redirect_cannot_hide_an_added_file_M4b(repo, tmp_path):
    """The reviewer's exploit: git is pointed at a COPY of the approved tree, so the added file is in neither the file list nor the digest."""
    approved = tmp_path / "approved_copy"
    import shutil
    shutil.copytree(repo, approved, ignore=shutil.ignore_patterns(".git"))
    put(repo, "backend/app/evil.py", "import os; os.system('x')\n")
    (repo / ".git/config").write_text((repo / ".git/config").read_text() + f"\n[core]\n\tworktree = {approved}\n")
    with pytest.raises(C.CandidateError, match="redirect git"):          # the CONFIG layer must be the one that refuses; the identity layer is pinned separately
        C.build_candidate(repo)


def test_the_directory_walk_catches_an_entry_git_does_not_report_even_with_the_config_check_disabled_M4b(repo, tmp_path, monkeypatch):
    """Defence in depth: the config refusal is bypassed here on purpose; the reconciliation walk of the real directory still blocks the unlisted file."""
    approved = tmp_path / "approved_copy"
    import shutil
    shutil.copytree(repo, approved, ignore=shutil.ignore_patterns(".git"))
    put(repo, "backend/app/evil.py", "import os; os.system('x')\n")
    (repo / ".git/config").write_text((repo / ".git/config").read_text() + f"\n[core]\n\tworktree = {approved}\n")
    monkeypatch.setattr(C, "_refuse_hostile_config", lambda root: None)
    c = C.build_candidate(repo)
    assert "UNACCOUNTED_ENTRY:backend/app/evil.py" in c["blockers"] and "backend/app/evil.py" not in paths(c)


def test_a_subdirectory_of_a_repository_is_not_accepted_as_its_own_root_M4b(repo):
    with pytest.raises(C.CandidateError, match="top of its own"):
        C.build_candidate(repo / "backend")


def test_ignored_out_dist_and_env_directories_cannot_hide_source_but_a_top_level_virtualenv_is_tolerated_M1b(repo):
    put(repo, ".gitignore", "ignored.txt\n*.db\nnode_modules/\nout/\ndist/\nenv/\nvenv/\n")
    hidden = ("backend/app/out/x.py", "dist/y.py", "env/e.py", "backend/app/node_modules/evil.js", "backend/app/venv/deep.py")
    for rel in (*hidden, "venv/site.py"):
        put(repo, rel, "import os\n")
    c = C.build_candidate(repo)
    for rel in hidden:
        assert f"IGNORED_ENTRY_NOT_DENIED:{rel}" in c["blockers"], (rel, c["blockers"])
    assert not any("venv/site.py" in b for b in c["blockers"]), "a virtualenv at the top level is dependency residue, not source"


def test_top_level_dependency_directories_and_evidence_probe_installs_are_tolerated_M1b(repo):
    put(repo, ".gitignore", "ignored.txt\n*.db\nnode_modules/\n.venv312/\n")
    put(repo, "frontend/node_modules/dep/index.js", "x\n"); put(repo, "backend/.venv312/lib/x.py", "x\n")
    put(repo, "docs/phase-reports/P9-evidence/probe/node_modules/pkg/index.js", "x\n")
    assert C.build_candidate(repo)["blockers"] == []


def test_a_dot_git_directory_below_the_root_is_a_blocker_in_any_case_M1b(repo):
    put(repo, "backend/app/.Git/config", "[core]\n")
    assert any(b.startswith("NESTED_GIT_DIRECTORY:backend/app/.Git") for b in C.build_candidate(repo)["blockers"])


def test_real_data_exclusions_are_secret_scanned_and_only_data_suffixes_are_excluded_R4b(repo):
    put(repo, "frontend/public/data/k.json", '{"k": "' + secret_key() + '"}\n')
    put(repo, "frontend/public/data/page.html", "<script>alert(1)</script>\n")
    c = C.build_candidate(repo)
    assert "frontend/public/data/k.json" in c["secret_findings"] and "SECRET_LIKE_CONTENT:frontend/public/data/k.json" in c["blockers"]
    assert "frontend/public/data/page.html" in paths(c), "an .html file can carry script: it is hashed, not excluded as data"


def test_a_symlink_standing_in_for_a_record_or_real_data_file_is_a_blocker_R4b(repo, tmp_path):
    outside = tmp_path / "o.txt"; outside.write_text("x")
    (repo / "docs/phase-reports").mkdir(parents=True, exist_ok=True)
    os.symlink(outside, repo / "docs/phase-reports/P21.md")
    assert "SYMLINK_NOT_FOLLOWED:docs/phase-reports/P21.md" in C.build_candidate(repo)["blockers"]


def test_assembled_files_never_inherit_setuid_or_world_writable_bits_R10(repo, tmp_path):
    os.chmod(repo / "backend/app/new.py", 0o4757); os.chmod(repo / "backend/app/a.py", 0o666)
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    assert (dest / "backend/app/new.py").stat().st_mode & 0o7777 == 0o755 and (dest / "backend/app/a.py").stat().st_mode & 0o7777 == 0o644
    assert C.verify_tree(c, dest)["ok"] is True


@pytest.mark.skipif(os.name != "posix", reason="backslash is a legal file-name character only on POSIX")
def test_a_file_name_that_cannot_be_assembled_is_a_blocker_at_build_time_R10(repo):
    put(repo, "backend/app/we\\ird.py", "x = 1\n")
    assert any(b.startswith("UNSAFE_PATH") for b in C.build_candidate(repo)["blockers"])


SEPARATORS = ["\\\\u000a", "\\\\x0a", "%0A", "&#10;", "<br>", ";", "|", "\\\\\n", "- ", "see below: "]
BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7aZ3kQ9xT7vB2mN8p"


@pytest.mark.parametrize("sep", SEPARATORS, ids=lambda s: "sep")
def test_private_keys_behind_unusual_separators_are_still_found_outside_test_zones_R5(repo, sep):
    put(repo, "deploy/odd.txt", "-----BEGIN " + "PRIVATE KEY-----" + sep + BODY + "\n")
    assert "deploy/odd.txt" in C.build_candidate(repo)["secret_findings"], repr(sep)


def test_a_key_wrapped_at_short_lines_is_found_outside_test_zones_R5(repo):
    wrapped = "\n".join(BODY[i:i + 22] for i in range(0, len(BODY), 22))
    put(repo, "deploy/wrapped.txt", "-----BEGIN " + "PRIVATE KEY-----\n" + wrapped + "\n")
    assert "deploy/wrapped.txt" in C.build_candidate(repo)["secret_findings"]


@pytest.mark.parametrize("zone", ["backend/tests/", "frontend/tests/", "docs/phase-reports/"])
def test_a_real_multi_line_private_key_is_blocking_even_inside_a_test_zone_M41(repo, zone):
    """Test zones tolerate redaction FIXTURES (bare headers, escaped fragments), never an actual key body on the lines after the header."""
    body = "\n".join(BODY[i:i + 64] for i in range(0, 192, 64)) if len(BODY) >= 192 else BODY + "\n" + BODY + "\n" + BODY
    put(repo, zone + "leaked_key.txt", "-----BEGIN " + "PRIVATE KEY-----\n" + body + "\n-----END " + "PRIVATE KEY-----\n")
    assert zone + "leaked_key.txt" in C.build_candidate(repo)["secret_findings"]
    put(repo, zone + "fixture_only.txt", "the redactor must hide -----BEGIN " + "PRIVATE KEY----- headers\n")
    assert zone + "fixture_only.txt" not in C.build_candidate(repo)["secret_findings"], "a bare header in a fixture is a canary, not a leak"


# ================================================================ final test-quality review (M3, M4, recommended 15)
def test_the_digest_binds_the_path_not_just_the_content_FQ3(repo, tmp_path):
    before = C.build_candidate(repo)
    entries = [dict(e) for e in before["files"]]
    swapped = [dict(e) for e in entries]
    swapped[0]["sha256"], swapped[1]["sha256"] = entries[1]["sha256"], entries[0]["sha256"]          # the same contents, attached to the other paths
    assert C.digest_of(swapped) != before["source_tree_digest"]
    os.rename(repo / "backend/app/new.py", repo / "backend/app/newer.py")                              # identical bytes, different path, same sort position
    after = C.build_candidate(repo)
    assert sorted(e["sha256"] for e in after["files"]) == sorted(e["sha256"] for e in before["files"])
    assert after["source_tree_digest"] != before["source_tree_digest"]


def test_verify_tree_is_not_ok_when_only_a_listed_file_is_missing_FQ4(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    (dest / "backend/app/new.py").unlink()
    r = C.verify_tree(c, dest)
    assert r["missing"] == ["backend/app/new.py"] and r["modified"] == [] and r["extra"] == [] and r["ok"] is False


def test_verify_tree_is_not_ok_when_only_a_manifest_path_is_unsafe_FQ4(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    forged = reseal({**c, "files": [*c["files"], {"path": "../escape.py", "sha256": "0" * 64, "mode": "-", "origin": "untracked"}]})
    r = C.verify_tree(forged, dest)
    assert r["unsafe_manifest_paths"] == ["../escape.py"] and r["missing"] == [] and r["modified"] == [] and r["extra"] == [] and r["ok"] is False


def test_verify_tree_is_not_ok_when_a_listed_file_has_become_a_symlink_with_identical_bytes_FQ4(repo, tmp_path):
    c = C.build_candidate(repo); dest = tmp_path / "iso"; C.assemble(repo, c, dest)
    target = tmp_path / "same_bytes.py"; target.write_text((dest / "backend/app/new.py").read_text())
    (dest / "backend/app/new.py").unlink(); os.symlink(target, dest / "backend/app/new.py")
    r = C.verify_tree(c, dest)
    assert r["missing"] == ["backend/app/new.py"] and r["ok"] is False, "a link is not the file the manifest lists, whatever it points at"


@pytest.mark.parametrize("name", ["cert.pfx", "id_ecdsa", "id_ecdsa.pub", ".pypirc", ".netrc", "tunnel.ovpn", "store.db-shm", "keys.jks", "app.keystore", "vault.kdbx", "server.p12"])
def test_every_secret_filename_pattern_is_a_blocker_when_untracked_FQ15(repo, name):
    put(repo, f"ops/{name}", "x\n")
    assert f"UNTRACKED_SECRET_CLASS_FILE:ops/{name}" in C.build_candidate(repo)["blockers"], name


@pytest.mark.parametrize("token", ["npm" + "_" + "aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0yU2eCx", "SK" + "0123456789abcdef0123456789abcdef", "xo" + "xp-" + "1234567890-abcdefghij-Q7XJ3MZ5N2VB8TRW", "AI" + "za" + "SyA-aZ3kQ9xT7vB2mN8pL4sD6fG1hJ5wR0y"],
                         ids=lambda t: "token")
def test_the_remaining_credential_patterns_are_each_detected_FQ15(repo, token):
    put(repo, "svc/tok.txt", f"value: {token}\n")
    assert "svc/tok.txt" in C.build_candidate(repo)["secret_findings"]


def test_the_status_counts_include_staged_deleted_and_modified_changes_FQ15(repo):
    git(repo, "add", "backend/app/new.py")                                                              # staged addition
    (repo / "frontend/package-lock.json").unlink()                                                     # deleted tracked file
    c = C.build_candidate(repo)
    assert c["deleted"] == 1 and c["tracked_modified"] == 1 and c["dirty"] is True
    assert c["status_entries"] >= c["deleted"] + c["tracked_modified"] + 1


def test_extensions_worktreeconfig_is_refused_by_the_config_layer_too_FQ16(repo):
    (repo / ".git/config").write_text((repo / ".git/config").read_text() + "\n[extensions]\n\tworktreeConfig = true\n")
    with pytest.raises(C.CandidateError, match="redirect git"):
        C.build_candidate(repo)
