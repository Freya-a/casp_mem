import unittest
import round2

class Round2Tests(unittest.TestCase):
    def test_question_clause_is_blocked(self):
        row={'old_clauses':[{'text':'What color is it?'},{'text':'The color is red.'}],'scenario_type':'A','gold_affected_ids':['c1']}
        self.assertIn('question_clause',round2.extra_checks(row))
    def test_duration_and_attitude_are_b(self):
        for old in ('My best time is 25 minutes.', 'I prefer cats to dogs.', 'I have class on Thursdays.'):
            row={'old_clauses':[{'id':'c1','text':old}],'scenario_type':'A','gold_affected_ids':['c1']}
            self.assertIn('time_frequency_attitude_requires_B',round2.extra_checks(row))
    def test_c_requires_multiple_affected_clauses(self):
        row={'old_clauses':[{'id':'c1','text':'I have a cat.'}],'scenario_type':'C','gold_affected_ids':['c1']}
        self.assertIn('C_requires_direct_and_derived_affected_clauses',round2.extra_checks(row))
    def test_evidence_pointer_requires_user_and_exact_content(self):
        doc={'turns':[{'role':'assistant','content':'I moved.'},{'role':'user','content':'I moved.'}]}
        with self.assertRaises(ValueError):round2.verified_user_quote(doc,'/turns/0/content','I moved.')
        with self.assertRaises(ValueError):round2.verified_user_quote(doc,'/turns/1/content','I changed.')
        self.assertEqual(round2.verified_user_quote(doc,'/turns/1/content','I moved.'),'I moved.')
    def test_invariant_verdict_requires_support_quote_in_invariant_spans(self):
        spans=[{'text':'I like tea.'}]
        self.assertFalse(round2.accept_invariant_judgment({'verdict':'yes','support_quote':'I like coffee.'},spans))
        self.assertFalse(round2.accept_invariant_judgment({'verdict':'uncertain','support_quote':'I like tea.'},spans))
        self.assertTrue(round2.accept_invariant_judgment({'verdict':'yes','support_quote':'I like tea.'},spans))

class SeedTests(unittest.TestCase):
    def test_derived_case_requires_two_affected_and_independent_invariant(self):
        import round2_seeded
        for sid, seed in round2_seeded.SEEDS.items():
            if seed['scenario_type']=='C':
                self.assertGreaterEqual(len(seed['affected_clause_numbers']),2,sid)
                self.assertGreater(len(seed['old_clause_texts']),len(seed['affected_clause_numbers']),sid)

class PastTenseTypeTests(unittest.TestCase):
    def test_old_disliked_attitude_cannot_be_a(self):
        row={'old_clauses':[{'id':'c1','text':'The user disliked science fiction.'}],'scenario_type':'A','gold_affected_ids':['c1']}
        self.assertIn('time_frequency_attitude_requires_B',round2.extra_checks(row))

class DurationClassificationTests(unittest.TestCase):
    def test_how_long_duration_change_cannot_be_a(self):
        row={'old_clauses':[{'id':'c1','text':'The user has used the device for six months.'}],'scenario_type':'A','gold_affected_ids':['c1'],'qa_updated':{'question':'How long have I used the device?'}}
        self.assertIn('time_frequency_attitude_requires_B',round2.extra_checks(row))

class MonetaryClassificationTests(unittest.TestCase):
    def test_monthly_income_amount_replacement_is_not_automatically_frequency(self):
        row={'old_clauses':[{'id':'c1','text':'The user has a monthly income of $1000.'}],'scenario_type':'A','gold_affected_ids':['c1'],'qa_updated':{'question':'What is the current monthly income?'}}
        self.assertNotIn('time_frequency_attitude_requires_B',round2.extra_checks(row))
