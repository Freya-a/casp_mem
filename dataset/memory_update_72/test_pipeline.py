import unittest
import pipeline

class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.row = {'id':'x', 'scenario_type':'B', 'old_memory':'I run weekly. I like tea.', 'new_evidence':'I run daily.',
          'old_clauses':[{'id':'c1','text':'I run weekly.','start_char':0,'end_char_exclusive':13}, {'id':'c2','text':'I like tea.','start_char':14,'end_char_exclusive':25}],
          'gold_affected_ids':['c1'], 'gold_invariant_spans':[{'clause_id':'c2','text':'I like tea.','start_char':14,'end_char_exclusive':25}],
          'qa_updated':{'question':'How often?','answer':'Daily.'}, 'qa_invariant':{'question':'What drink?','answer':'Tea.'}}
    def test_valid_row(self):
        self.assertEqual(pipeline.validate_annotation(self.row), [])
    def test_bad_offset_and_overlap_rejected(self):
        self.row['gold_invariant_spans'][0]['clause_id']='c1'
        self.assertTrue(pipeline.validate_annotation(self.row))
    def test_duplicate_ids_and_candidates_rejected(self):
        errors=pipeline.validate_collection([self.row, self.row])
        self.assertTrue(any('duplicate' in e for e in errors))
    def test_pointer_escaping_and_invalid_index(self):
        self.assertEqual(pipeline.resolve_pointer({'a/b': ['ok']}, '/a~1b/0'), 'ok')
        with self.assertRaises((KeyError, ValueError, IndexError)): pipeline.resolve_pointer({'x': []}, '/x/0')
    def test_frequency_must_be_b(self):
        self.row['scenario_type']='A'
        self.assertIn('frequency_time_attitude_requires_B', pipeline.validate_annotation(self.row))

if __name__=='__main__': unittest.main()

class AnnotationMaterialTests(unittest.TestCase):
    def test_extract_rejects_new_evidence_not_in_source(self):
        candidate={'source': {'new_source_turns':[{'text':'I run daily.'}]}}
        annotation={'new_evidence':'I swim daily.'}
        self.assertIn('new_evidence_not_source_quote',pipeline.validate_material(candidate,annotation))
    def test_extract_accepts_exact_quote(self):
        candidate={'source': {'new_source_turns':[{'text':'Now I run daily.'}]}}
        self.assertEqual(pipeline.validate_material(candidate,{'new_evidence':'I run daily.'}),[])

class CostTests(unittest.TestCase):
    def test_cost_requires_explicit_prices_and_usage(self):
        import preannotate
        self.assertIsNone(preannotate.estimate_cost({'prompt_tokens':100, 'completion_tokens':50},None,None))
        self.assertEqual(preannotate.estimate_cost({'prompt_tokens':1000000,'completion_tokens':500000},2,8),6.0)

class RepairTests(unittest.TestCase):
    def test_repair_selection_preserves_source_and_supplies_validation_feedback(self):
        import repair_trial
        candidate={'id':'x','source':{'dataset':'LongMemEval'}}
        prior={'sample_id':'x','status':'mechanical_reject','validation_errors':['insufficient_clauses'],'parsed':{'accept':True}}
        repaired=repair_trial.prepare_candidate(candidate,prior)
        self.assertEqual(repaired['source'], candidate['source'])
        self.assertIn('insufficient_clauses', repaired['repair_feedback']['validation_errors'])
        self.assertNotIn('repair_feedback',candidate)

class MonetaryTypeTests(unittest.TestCase):
    def test_salary_amount_does_not_trigger_frequency_rule(self):
        text='My monthly income is $1000. I own a bicycle.';first='My monthly income is $1000.';second='I own a bicycle.'
        row={'id':'x','scenario_type':'A','old_memory':text,'new_evidence':'My monthly income is $2000.', 'old_clauses':[{'id':'c1','text':first,'start_char':0,'end_char_exclusive':len(first)},{'id':'c2','text':second,'start_char':len(first)+1,'end_char_exclusive':len(text)}], 'gold_affected_ids':['c1'],'gold_invariant_spans':[{'clause_id':'c2','text':second,'start_char':len(first)+1,'end_char_exclusive':len(text)}], 'qa_updated':{'question':'What is my monthly income?','answer':'$2000'},'qa_invariant':{'question':'What do I own?','answer':'a bicycle'}}
        self.assertNotIn('frequency_time_attitude_requires_B',pipeline.validate_annotation(row))
