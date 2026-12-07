import unittest
import official_qa

class OfficialQaTests(unittest.TestCase):
    def test_halu_uses_original_question_answer_and_all_evidence_points(self):
        row={'id':'x','source':{'dataset':'HaluMem-Medium','official_qa':{'question':'Original?','answer':'Original answer','evidence':[{'memory_content':'p1'},{'memory_content':'p2'}],'key_memory_points':['p1','p2']}}}
        prepared=official_qa.halu_input(row,'System answer')
        self.assertEqual(prepared['question'],'Original?')
        self.assertEqual(prepared['key_memory_points'],'p1\np2')
        self.assertIn('Original answer',prepared['prompt'])
        self.assertIn('p1\np2',prepared['prompt'])
    def test_halu_rejects_conflicting_key_memory_points(self):
        row={'id':'x','source':{'dataset':'HaluMem-Medium','official_qa':{'question':'Q','answer':'A','evidence':[{'memory_content':'p1'}],'key_memory_points':['different']}}}
        with self.assertRaises(ValueError):official_qa.halu_input(row,'answer')
    def test_halu_rates_match_official_all_and_valid_denominators(self):
        out=official_qa.halu_metrics(['Correct','Hallucination','Omission',None])
        self.assertEqual(out['hallucination_qa_ratio(all)'],0.25)
        self.assertAlmostEqual(out['hallucination_qa_ratio(valid)'],1/3)
        self.assertEqual(out['qa_valid_num'],3)
    def test_long_export_preserves_official_question_type_and_answer(self):
        row={'id':'x','source':{'dataset':'LongMemEval','original_question_type':'temporal-reasoning','official_qa':{'question':'Original?','answer':'5 days'}}}
        ref,hyp=official_qa.long_official_record(row,'five days')
        self.assertEqual(ref['question_type'],'temporal-reasoning')
        self.assertEqual(ref['question'],'Original?')
        self.assertEqual(hyp,{'question_id':'x','hypothesis':'five days'})

class OfficialParserTests(unittest.TestCase):
    def test_only_official_fenced_valid_labels_are_counted(self):
        self.assertEqual(official_qa.parse_halu('```json\n{"evaluation_result":"Hallucination"}\n```'),'Hallucination')
        self.assertIsNone(official_qa.parse_halu('{"evaluation_result":"Hallucination"}'))
        self.assertIsNone(official_qa.parse_halu('```json\n{"evaluation_result":"Other"}\n```'))
    def test_official_prediction_must_not_be_replaced_by_custom_qa_prediction(self):
        import tempfile,json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'dataset.jsonl').write_text(json.dumps({'id':'x'})+'\n');(p/'pred.jsonl').write_text(json.dumps({'sample_id':'x','qa_updated_pred':'answer'})+'\n')
            with self.assertRaises(ValueError):official_qa.load_inputs(p/'dataset.jsonl',p/'pred.jsonl')
