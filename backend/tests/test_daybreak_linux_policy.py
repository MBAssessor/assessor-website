"""Run as root in the isolated Linux TEST environment, never a deployment.

Only synthetic PUBLIC designation files under one new /opt test directory are
created. The real policy reader performs the OS ownership/NOFOLLOW/SHA checks.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.core import global_mb_policy


@pytest.mark.parametrize('case', ['trusted','writable_leaf','symlink_leaf',
                                 'bad_manifest','writable_parent','wrong_owner'])
def test_real_linux_policy_filesystem_boundary(case):
    assert os.name == 'posix' and os.geteuid() == 0, 'requires isolated Linux root fixture invocation'
    parent = Path('/opt')
    st = parent.stat()
    assert st.st_uid == 0 and not st.st_mode & 0o022 and not parent.is_symlink()
    root = parent / ('assessor-daybreak-policy-test-' + uuid4().hex)
    root.mkdir(mode=0o755)
    source = root / 'global_mb_policy.py'
    policy_path = root / global_mb_policy.POLICY_NAME
    manifest_path = root / global_mb_policy.BINDING_NAME
    raw = json.dumps({'schema':'VM120_GLOBAL_MB_ADMIN_PRINCIPALS_V1','principals':[
        {'user_id':1,'expected_role':'admin','expected_normalized_email':'one@example.test',
         'expected_organization_client_id':1}]}).encode()
    binding = {'schema':'VM120_GLOBAL_MB_POLICY_BINDING_V1', 'policy_file':global_mb_policy.POLICY_NAME,
               'policy_sha256':hashlib.sha256(raw).hexdigest()}
    try:
        original = Path(global_mb_policy.__file__).read_bytes()
        source.write_bytes(original)
        assert hashlib.sha256(source.read_bytes()).digest() == hashlib.sha256(original).digest()
        policy_path.write_bytes(raw)
        manifest_path.write_text(json.dumps(binding))
        for path in (source, policy_path, manifest_path):
            path.chmod(0o444)
        spec = importlib.util.spec_from_file_location('synthetic_deployment_policy', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        actor = SimpleNamespace(id=1,client_id=1,email='one@example.test',is_active=True,
                                role=SimpleNamespace(name='admin'))
        assert module._read_fixed_policy() == raw
        assert module.is_designated_global_mb_admin(actor)
        if case == 'writable_leaf':
            policy_path.chmod(0o644)
        elif case == 'symlink_leaf':
            policy_path.unlink()
            policy_path.symlink_to(manifest_path)
        elif case == 'bad_manifest':
            manifest_path.chmod(0o644)
            manifest_path.write_text(json.dumps(binding | {'policy_sha256':'0'*64}))
            manifest_path.chmod(0o444)
        elif case == 'writable_parent':
            root.chmod(0o775)
        elif case == 'wrong_owner':
            os.chown(policy_path,65534,65534)
        if case != 'trusted':
            if case in {'writable_leaf','symlink_leaf','wrong_owner'}:
                with pytest.raises(ValueError, match='public_policy_leaf_untrusted'):
                    module._read_fixed_policy()
            else:
                assert module._read_fixed_policy() is None
            assert not module.is_designated_global_mb_admin(actor)
        actor.email = 'impostor@example.test'
        assert not module.is_designated_global_mb_admin(actor)
    finally:
        # Fixed owned test leaves only, no recursive deletion or store changes.
        root.chmod(0o755)
        for path in (source, policy_path, manifest_path):
            if path.exists() or path.is_symlink():
                path.unlink()
        root.rmdir()
