import json
import threading
from scripts.halumem_official_resumable import cached_function


def test_official_judgement_cache_survives_recreated_wrapper(tmp_path):
    counts={'completed':0,'cache_hits':0,'errors':0};calls=[]
    def judge(*args): calls.append(args);return {'score':'2'}
    wrapped=cached_function(judge,'integrity',tmp_path,counts,threading.Lock())
    assert wrapped('a','b')=={'score':'2'}
    wrapped=cached_function(judge,'integrity',tmp_path,counts,threading.Lock())
    assert wrapped('a','b')=={'score':'2'}
    assert len(calls)==1 and counts=={'completed':1,'cache_hits':1,'errors':0}
    assert len(list(tmp_path.glob('*.json')))==1


def test_failed_judgement_is_not_cached(tmp_path):
    counts={'completed':0,'cache_hits':0,'errors':0}
    def judge(*args):raise ValueError('invalid')
    wrapped=cached_function(judge,'integrity',tmp_path,counts,threading.Lock())
    import pytest
    with pytest.raises(ValueError):wrapped('a')
    assert counts['errors']==1 and not list(tmp_path.iterdir())
