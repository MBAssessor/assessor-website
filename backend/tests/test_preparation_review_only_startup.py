"""Authority flags cannot activate via real service startup overrides."""
import ast
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

BACKEND=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BACKEND))
from app.db.startup_bootstrap import require_preparation_review_only

class PreparationReviewOnlyStartupTests(unittest.TestCase):
    def test_old_rollback_config_and_both_false_allowed(self):
        require_preparation_review_only(SimpleNamespace())
        require_preparation_review_only(SimpleNamespace(PREPARATION_FINAL_AUTHORITY_ENABLED=False,
            PREPARATION_FORM_REVIEW_COMPLETION_ENABLED=False))

    def test_either_authority_flag_true_rejected(self):
        for name in ('PREPARATION_FINAL_AUTHORITY_ENABLED','PREPARATION_FORM_REVIEW_COMPLETION_ENABLED'):
            with self.subTest(name=name),self.assertRaisesRegex(RuntimeError,'authority_flags_off'):
                require_preparation_review_only(SimpleNamespace(**{name:True}))

    def startup(self,path,settings):
        tree=ast.parse(path.read_text(encoding='utf8'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='on_startup')
        first=node.body[0]
        self.assertIsInstance(first,ast.Expr)
        self.assertEqual(ast.unparse(first.value),'require_preparation_review_only(settings)')
        node.decorator_list=[]
        bootstrap,remote,sync=Mock(return_value=[]),Mock(return_value=None),Mock(return_value=None)
        namespace={'settings':settings,'require_preparation_review_only':require_preparation_review_only,
            'bootstrap_development_schema':bootstrap,'start_remote_poll_scheduler':remote,
            'start_em_vartai_sync_scheduler':sync,'Base':SimpleNamespace(metadata=object()),
            'engine':object(),'_ensure_clients_columns':Mock(),'logger':Mock(),
            'RemotePollSchedulerHandle':type('RemoteHandle',(),{}),
            'EmVartaiSyncSchedulerHandle':type('SyncHandle',(),{}),'app':SimpleNamespace(state=SimpleNamespace())}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),namespace)
        return namespace['on_startup'],bootstrap,remote,sync

    def test_actual_main_rejects_before_db_or_scheduler_calls(self):
        for name in ('PREPARATION_FINAL_AUTHORITY_ENABLED','PREPARATION_FORM_REVIEW_COMPLETION_ENABLED'):
            with self.subTest(name=name):
                call,bootstrap,remote,sync=self.startup(BACKEND/'app/main.py',SimpleNamespace(**{name:True}))
                with self.assertRaisesRegex(RuntimeError,'authority_flags_off'):call()
                bootstrap.assert_not_called();remote.assert_not_called();sync.assert_not_called()

    def test_false_flags_keep_existing_startup_sequence(self):
        settings=SimpleNamespace(PREPARATION_FINAL_AUTHORITY_ENABLED=False,
            PREPARATION_FORM_REVIEW_COMPLETION_ENABLED=False,FX_REFERENCE_ENABLED=False)
        call,bootstrap,remote,sync=self.startup(BACKEND/'app/main.py',settings)
        call();bootstrap.assert_called_once();remote.assert_called_once();sync.assert_called_once()

if __name__=='__main__':unittest.main()
