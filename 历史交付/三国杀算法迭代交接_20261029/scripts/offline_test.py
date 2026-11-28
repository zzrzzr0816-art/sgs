"""Run local tests with network connections blocked before test collection."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from decision_engine.offline_guard import no_network
    with no_network() as audit:
        import pytest
        result = pytest.main(sys.argv[1:] or ['tests', '-q'])
    print('OFFLINE_NETWORK_AUDIT', audit)
    return result


if __name__ == '__main__':
    raise SystemExit(main())
