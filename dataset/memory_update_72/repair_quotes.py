#!/usr/bin/env python3
"""Repair the exact source quote of a previously reviewed C case, transparently."""
import copy
import batch_build,preannotate,strict_recheck
OUT=batch_build.OUT

def repair(decision):
    if decision.get('id')!='lme-ba61f0b9' or decision.get('errors')!=['unverifiable_invariant_quote']:return None
    x=copy.deepcopy(decision);a=x['audit'];a['original_invariant_quote']=a['invariant_quote'];a['invariant_quote']='my former manager, Rachel';a['verbatim_quote_repair']='Source-verified replacement of paraphrase; audit rationale itself cites this exact phrase.'
    errors=strict_recheck.check_positive(a,x['row'])
    if errors:return None
    x['status']='accepted';x['reason']=None;x['errors']=[];return x

def main():
    latest={x['id']:x for x in preannotate.read(OUT/'strict_decisions.jsonl')};fixed=repair(latest.get('lme-ba61f0b9',{}))
    if fixed:batch_build.append(OUT/'strict_decisions.jsonl',fixed);print('Quote repair recorded:',fixed['id'])
    else:print('No eligible quote repair')
if __name__=='__main__':main()
