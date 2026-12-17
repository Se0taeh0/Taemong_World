import _paths
import subprocess
import unittest
from pathlib import Path

class ServiceGuard(unittest.TestCase):
    def test_service_handoff(self):
        for script in ('switch_to_relay','restore_hermes'):
            source=(Path(__file__).parents[1]/'ops'/(script+'.sh')).read_text()
            start=source.index('"$SYSCTL" --user stop')
            end=source.index('\n',source.index('[[ "$state"',start))
            self.assertLess(end,source.index('"$SYSCTL" --user start'))
            guard=source[start:end]
            fake="""set -eu
SYSCTL=fake
fake() {
    case "$2" in
        stop) return "$STOP_RC" ;;
        show) echo "$STATE" ;;
        *) exit 42 ;;
    esac
}
"""
            for rc,state,ok in [(1,'inactive',False),(0,'active',False),(0,'deactivating',False),(0,'',False),(0,'inactive',True)]:
                result=subprocess.run(['/bin/bash','-c',fake+guard],env={'STOP_RC':str(rc),'STATE':state})
                self.assertEqual(result.returncode==0,ok)

if __name__=='__main__':
    unittest.main()
