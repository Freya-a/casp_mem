import unittest
import batch_build

class BatchSafetyTests(unittest.TestCase):
    def test_question_revealing_updated_number_is_isolated(self):
        self.assertTrue(batch_build.answer_leaks('Now that there are 6 women on the team, how many are there?', '6'))
        self.assertFalse(batch_build.answer_leaks('How many women are on the team?', '6'))
    def test_user_pointer_must_come_from_selected_user_turns(self):
        candidate={'source':{'new_source_turns':[{'json_pointer':'/turns/1/content','text':'I moved.'}]}}
        doc={'turns':[{'role':'assistant','content':'I moved.'},{'role':'user','content':'I moved.'}]}
        self.assertEqual(batch_build.lock_evidence(candidate,doc,'/turns/1/content'),'I moved.')
        with self.assertRaises(ValueError):batch_build.lock_evidence(candidate,doc,'/turns/0/content')
    def test_preference_coexistence_or_uncertainty_is_quarantined(self):
        self.assertFalse(batch_build.accept_consistency({'verdict':'yes','preference_coexistence':'possible','question_leaks_updated_value':False}))
        self.assertFalse(batch_build.accept_consistency({'verdict':'yes','preference_coexistence':'uncertain','question_leaks_updated_value':False}))
        self.assertFalse(batch_build.accept_consistency({'verdict':'yes','preference_coexistence':'no','question_leaks_updated_value':True}))
        self.assertTrue(batch_build.accept_consistency({'verdict':'yes','preference_coexistence':'no','question_leaks_updated_value':False}))
    def test_resume_must_not_count_errors_as_rejected_candidates(self):
        self.assertFalse(batch_build.is_final_status('api_error'))
        self.assertTrue(batch_build.is_final_status('quarantined'))
        self.assertTrue(batch_build.is_final_status('accepted'))

class StrictAuditTests(unittest.TestCase):
    def test_audit_must_demonstrate_source_quotes_and_no_leak_or_coexistence(self):
        import strict_audit
        row={'new_evidence':'I now go twice a week.','source':{'old_source_turns':[{'text':'I went once a week. I own a bike.'}]}}
        result={'verdict':'yes','old_fact_quote':'I went once a week.','new_fact_quote':'I now go twice a week.','invariant_quote':'I own a bike.','old_fact_may_still_hold':False,'new_value_exposed_in_question':False,'preference_coexistence_possible':False}
        self.assertEqual(strict_audit.strict_result_errors(result,row),[])
        result['invariant_quote']='I own a car.'
        self.assertIn('unverifiable_invariant_quote',strict_audit.strict_result_errors(result,row))
        result['old_fact_may_still_hold']=True
        self.assertIn('old_fact_may_still_hold',strict_audit.strict_result_errors(result,row))

class AdditionalSourceTests(unittest.TestCase):
    def test_extra_candidate_uses_source_sessions_only_and_preserves_official_qa(self):
        import batch_extra_long
        rec={'question_id':'x','question_type':'temporal-reasoning','question':'When?','answer':'y', 'answer_session_ids':['a','b'], 'haystack_session_ids':['a','b'], 'haystack_dates':['2020','2021'],'haystack_sessions':[[{'role':'user','content':'I did X.'},{'role':'assistant','content':'Hello'}],[{'role':'user','content':'I did Y.'}]]}
        c=batch_extra_long.to_candidate(rec,0)
        self.assertEqual(c['source']['source_file'],'dataset/LongMemEval/longmemeval_s_cleaned.json')
        self.assertEqual(c['source']['official_qa']['answer'],'y')
        self.assertEqual(len(c['source']['old_source_turns']),1)
        self.assertEqual(c['source']['new_source_turns'][0]['text'],'I did Y.')

class FinalSelectionTests(unittest.TestCase):
    def test_balanced_halu_selection_prefers_underrepresented_users(self):
        import batch_finalize
        rows=[{'id':str(i),'source':{'source_record_id':u}} for i,u in enumerate(['u1','u1','u1','u1','u2','u2','u2','u3','u3','u3'])]
        picked=batch_finalize.balanced_halu(rows,9)
        from collections import Counter
        self.assertEqual(Counter(x['source']['source_record_id'] for x in picked),{'u1':3,'u2':3,'u3':3})

class FinalPointerTests(unittest.TestCase):
    def test_final_check_resolves_halumem_pointer_inside_jsonl_line(self):
        import batch_finalize
        user={'uuid':'u','sessions':[{'dialogue':[{'role':'user','content':'I now work elsewhere.'}],'questions':[{'question':'Q?','answer':'A','evidence':[]}]}]}
        row={'id':'x','scenario_type':'A','old_memory':'I work here. I own a bike.','new_evidence':'I now work elsewhere.',
             'old_clauses':[{'id':'c1','text':'I work here.','start_char':0,'end_char_exclusive':12},{'id':'c2','text':'I own a bike.','start_char':13,'end_char_exclusive':26}],
             'gold_affected_ids':['c1'],'gold_invariant_spans':[{'clause_id':'c2','text':'I own a bike.','start_char':13,'end_char_exclusive':26}],
             'qa_updated':{'question':'Where do I work?','answer':'elsewhere'},'qa_invariant':{'question':'What do I own?','answer':'a bike'},
             'source':{'dataset':'HaluMem-Medium','source_file':'h','dataset_line_one_based':1,'memory_point_json_pointer':'/sessions/0/memory_points/0','original_memory_point':{'memory_content':'new fact'},'selected_new_evidence_json_pointer':'/sessions/0/dialogue/0/content','official_question_json_pointer':'/sessions/0/questions/0','official_qa':{'original_question':user['sessions'][0]['questions'][0],'evidence':[],'key_memory_points':[]}},
             'batch_checks':{'invariant_qa':{'verdict':'yes','support_quote':'I own a bike.'},'consistency':{'verdict':'yes','preference_coexistence':'no','question_leaks_updated_value':False}}}
        self.assertEqual(batch_finalize.final_checks(row,{'h':[user]}),[])

class RefillTests(unittest.TestCase):
    def test_refill_skips_processed_and_used_sessions(self):
        import batch_refill
        c=[{'id':'a','source':{'memory_point_json_pointer':'/sessions/1/memory_points/0'}},{'id':'b','source':{'memory_point_json_pointer':'/sessions/2/memory_points/0'}},{'id':'c','source':{'memory_point_json_pointer':'/sessions/3/memory_points/0'}}]
        self.assertEqual(batch_refill.next_candidate(c,{'a'}, {'2'})['id'],'c')

class RecategorizationTests(unittest.TestCase):
    def test_only_unambiguous_category_errors_are_eligible(self):
        import batch_reclassify
        self.assertTrue(batch_reclassify.is_reclassifiable({'status':'quarantined','reason':'mechanical_or_preference_screen','detail':['time_frequency_attitude_requires_B'],'proposed_row':{'scenario_type':'A'}}))
        self.assertFalse(batch_reclassify.is_reclassifiable({'status':'quarantined','reason':'mechanical_or_preference_screen','detail':['time_frequency_attitude_requires_B','potentially_coexisting_preferences'],'proposed_row':{'scenario_type':'A'}}))

class ApiFailureTests(unittest.TestCase):
    def test_truncated_model_output_quarantines_instead_of_stopping_batch(self):
        self.assertTrue(batch_build.is_truncated_response(ValueError('truncated_response')))
        self.assertFalse(batch_build.is_truncated_response(ValueError('different error')))

class BalanceTypeTests(unittest.TestCase):
    def test_halu_balancing_prefers_valid_b_within_user(self):
        import batch_finalize
        rows=[{'id':'a1','scenario_type':'A','source':{'source_record_id':'u'}},{'id':'a2','scenario_type':'A','source':{'source_record_id':'u'}},{'id':'a3','scenario_type':'A','source':{'source_record_id':'u'}},{'id':'b1','scenario_type':'B','source':{'source_record_id':'u'}}]
        self.assertIn('b1',[x['id'] for x in batch_finalize.balanced_halu(rows,3)])

class PositiveAuditTests(unittest.TestCase):
    def test_neutrality_and_mutual_exclusivity_must_be_yes(self):
        import strict_recheck
        row={'scenario_type':'A','new_evidence':'I now live in Rome.','source':{'old_source_turns':[{'text':'I live in Paris. I own a cat.'}]}}
        audit={'verdict':'yes','correct_type':'A','old_fact_quote':'I live in Paris.','new_fact_quote':'I now live in Rome.','invariant_quote':'I own a cat.','mutually_exclusive':'yes','question_neutral':'yes','preference_safe':'not_applicable'}
        self.assertEqual(strict_recheck.check_positive(audit,row),[])
        audit['question_neutral']='uncertain'
        self.assertIn('question_not_confirmed_neutral',strict_recheck.check_positive(audit,row))
        audit['mutually_exclusive']='no'
        self.assertIn('not_confirmed_mutually_exclusive',strict_recheck.check_positive(audit,row))

class UpdatedQaTests(unittest.TestCase):
    def test_historical_only_question_is_quarantined(self):
        import qa_alignment
        self.assertTrue(qa_alignment.historical_only('What did Donald previously think of country music?'))
        self.assertFalse(qa_alignment.historical_only('What does Donald currently think of country music?'))
    def test_official_question_must_match_changed_topic_for_longmemeval(self):
        import qa_alignment
        audit={'targets_changed_fact':'yes','answer_matches_new':'yes','question_neutral':'yes','official_qa_same_update':'no'}
        self.assertIn('official_qa_not_same_update',qa_alignment.audit_errors(audit,True))

class OldFactAuditTests(unittest.TestCase):
    def test_all_claims_need_supported_verdict_and_verbatim_source_quotes(self):
        import old_fact_audit
        row={'old_clauses':[{'id':'c1','text':'The package arrived on January 15.'},{'id':'c2','text':'The user bought it on January 15.'}], 'source':{'old_source_turns':[{'text':'I bought it on January 15.'}]}}
        bad={'claims':[{'id':'c1','supported':'no','quotes':[]},{'id':'c2','supported':'yes','quotes':['I bought it on January 15.']}]}
        self.assertIn('unsupported_c1',old_fact_audit.check_claims(bad,row))
        bad['claims'][0]={'id':'c1','supported':'yes','quotes':['It arrived on January 15.']}
        self.assertIn('invalid_source_quote_c1',old_fact_audit.check_claims(bad,row))

class OfficialHaluAlignmentTests(unittest.TestCase):
    def test_unrelated_official_qa_does_not_pass(self):
        import halu_official_audit
        self.assertFalse(halu_official_audit.accept_official({'same_change':'no','answer_supported':'yes'}))
        self.assertFalse(halu_official_audit.accept_official({'same_change':'yes','answer_supported':'uncertain'}))
        self.assertTrue(halu_official_audit.accept_official({'same_change':'yes','answer_supported':'yes'}))

class LiteralQuoteRepairTests(unittest.TestCase):
    def test_quote_repair_requires_exact_source_text(self):
        import repair_quotes
        row={'source':{'old_source_turns':[{'text':'I met my former manager, Rachel yesterday.'}]},'scenario_type':'C','new_evidence':'6 women out of 10 people'}
        x={'id':'lme-ba61f0b9','status':'quarantined','errors':['unverifiable_invariant_quote'],'row':row,'audit':{'verdict':'yes','correct_type':'C','mutually_exclusive':'yes','question_neutral':'yes','preference_safe':'not_applicable','old_fact_quote':'my former manager, Rachel','new_fact_quote':'6 women out of 10 people','invariant_quote':'Rachel is my former manager.'}}
        self.assertEqual(repair_quotes.repair(x)['status'],'accepted')
        x['row']['source']['old_source_turns'][0]['text']='Other source.'
        self.assertIsNone(repair_quotes.repair(x))

class SingleSessionCandidateTests(unittest.TestCase):
    def test_user_turn_split_preserves_temporal_order(self):
        import batch_single_long
        rec={'question_id':'x','question_type':'single-session-user','question':'Q?','answer':'A','answer_session_ids':['a'],'haystack_session_ids':['a'],'haystack_dates':['2024'], 'haystack_sessions':[[{'role':'user','content':'I used to work here.'},{'role':'assistant','content':'ok'},{'role':'user','content':'I moved to a new place.'},{'role':'user','content':'Now I work there.'},{'role':'user','content':'I commute there.'}]]}
        c=batch_single_long.to_candidate(rec,0)
        self.assertTrue(all(x['turn_index']<y['turn_index'] for x in c['source']['old_source_turns'] for y in c['source']['new_source_turns']))

class PreferencePastTenseTests(unittest.TestCase):
    def test_past_tense_dislike_and_weak_positive_can_coexist(self):
        row={'old_clauses':[{'id':'c1','text':'Christopher disliked science fiction.'}],'gold_affected_ids':['c1'],'new_evidence':'I appreciate the creativity of science fiction.'}
        self.assertTrue(batch_build.pref_coexistence_risk(row))
    def test_explicit_no_longer_dislike_is_not_automatically_flagged(self):
        row={'old_clauses':[{'id':'c1','text':'Christopher disliked science fiction.'}],'gold_affected_ids':['c1'],'new_evidence':'I no longer dislike science fiction.'}
        self.assertFalse(batch_build.pref_coexistence_risk(row))

class AdditionalQualityGateTests(unittest.TestCase):
    def test_new_numeric_facts_in_question_are_leakage(self):
        self.assertTrue(batch_build.new_fact_leak_risk('With 6 women out of 10, how do groups compare?','There are 6 women out of 10.','There were 5 women out of 10.'))
        self.assertFalse(batch_build.new_fact_leak_risk('What is the best 5K time?','My 5K time is 25:50.','My 5K time was 27:12.'))
    def test_compound_persona_clause_is_quarantined(self):
        self.assertTrue(batch_build.overloaded_clause('Donna was born in 1999, resides in Los Angeles, has a business degree, and has an ENTP personality.'))
        self.assertFalse(batch_build.overloaded_clause('Donna was born in 1999.'))

class PreferenceExclusivityTests(unittest.TestCase):
    def test_used_to_like_and_now_like_other_does_not_prove_old_dislike(self):
        row={'old_clauses':[{'id':'c1','text':'Martin liked herbal tea.'}],'gold_affected_ids':['c1'],'new_evidence':'I used to like herbal tea, but now I enjoy kombucha.'}
        self.assertTrue(batch_build.pref_coexistence_risk(row))
    def test_used_to_dislike_the_same_thing_can_be_reviewed(self):
        row={'old_clauses':[{'id':'c1','text':'Martin disliked country music.'}],'gold_affected_ids':['c1'],'new_evidence':'I used to dislike country music, but now I like it.'}
        self.assertFalse(batch_build.pref_coexistence_risk(row))

class AdditionalHaluTests(unittest.TestCase):
    def test_additional_halu_keeps_complete_official_evidence_and_user_turns(self):
        import batch_extra_halu
        point={'is_update':'True','original_memories':['old'],'memory_content':'new fact'}
        question={'question':'Q?','answer':'A','evidence':[{'memory_content':'new fact','memory_type':'x'}]}
        user={'uuid':'u','persona_info':'Name: U','sessions':[{'memory_points':[point],'dialogue':[{'role':'user','content':'new'},{'role':'assistant','content':'no'}],'questions':[question]}]}
        rows=batch_extra_halu.user_candidates(user,1,set())
        self.assertEqual(rows[0]['source']['official_qa']['evidence'],question['evidence'])
        self.assertEqual(rows[0]['source']['official_qa']['key_memory_points'],['new fact'])
        self.assertEqual(len(rows[0]['source']['new_source_turns']),1)

class HaluInterveningUpdateTests(unittest.TestCase):
    def test_later_official_qa_linked_update_is_flagged(self):
        user={'sessions':[{'memory_points':[]},{'memory_points':[{'is_update':'True','original_memories':['[date][type]new fact']}]}]}
        source={'memory_point_json_pointer':'/sessions/0/memory_points/0','official_question_json_pointer':'/sessions/1/questions/0','original_memory_point':{'memory_content':'new fact'}}
        self.assertTrue(batch_build.has_intervening_official_update(user,source))
        source['official_question_json_pointer']='/sessions/0/questions/0'
        self.assertFalse(batch_build.has_intervening_official_update(user,source))

class TimeSensitiveInvariantTests(unittest.TestCase):
    def test_unqualified_age_as_invariant_is_isolated(self):
        row={'gold_invariant_spans':[{'text':'The user is 27 years old.'}]}
        self.assertTrue(batch_build.time_sensitive_invariant(row))
        self.assertFalse(batch_build.time_sensitive_invariant({'gold_invariant_spans':[{'text':'The user was born on 1998-02-15.'}]}))

class AcceptedReclassificationTests(unittest.TestCase):
    def test_only_accepted_misclassified_a_is_considered(self):
        import batch_post_reclassify
        row={'scenario_type':'A','old_clauses':[{'id':'c1','text':'The user has used it for six months.'}],'gold_affected_ids':['c1'],'qa_updated':{'question':'How long?'}}
        self.assertTrue(batch_post_reclassify.needs_reclassification({'status':'accepted','row':row}))
        row['scenario_type']='B'
        self.assertFalse(batch_post_reclassify.needs_reclassification({'status':'accepted','row':row}))

class MonetaryAmountGuardTests(unittest.TestCase):
    def test_monthly_salary_amount_mislabeled_b_is_isolated(self):
        row={'scenario_type':'B','old_clauses':[{'id':'c1','text':'Her monthly income was 10000 yuan.'}],'gold_affected_ids':['c1'],'qa_updated':{'question':'What is her monthly income?'}}
        self.assertTrue(batch_build.monetary_amount_mislabeled_b(row))
        row['qa_updated']['question']='How often is her salary paid?'
        self.assertFalse(batch_build.monetary_amount_mislabeled_b(row))

class HaluRankingTests(unittest.TestCase):
    def test_explicit_user_change_cue_ranks_before_unmarked_elaboration(self):
        def candidate(utterance):
            return {'id':'x','source':{'original_memory_point':{'memory_content':'User changed job title to director'},'new_source_turns':[{'text':utterance}]}}
        self.assertLess(batch_build.h_priority(candidate('I recently switched jobs and now work as director.')),batch_build.h_priority(candidate('The director job is very challenging.')))

class AtomicRepairTests(unittest.TestCase):
    def test_birth_fact_requires_name_and_birth_date_from_persona(self):
        import batch_atomic_repair
        self.assertEqual(batch_atomic_repair.birth_fact('[Recorded] Name: Jane Doe; Birth Date: 1990-01-02;'),('Jane Doe','1990-01-02'))
        self.assertIsNone(batch_atomic_repair.birth_fact('Name: Jane Doe; no birthday given'))

class NaturalQuestionTests(unittest.TestCase):
    def test_internal_source_metadata_is_not_a_natural_qa_question(self):
        self.assertTrue(batch_build.internal_metadata_question('What is her life goal according to her recorded persona information?'))
        self.assertFalse(batch_build.internal_metadata_question('What is her life goal?'))

class SemanticHaluRecallTests(unittest.TestCase):
    def test_similarity_recall_retains_actual_official_evidence(self):
        import batch_semantic_halu
        p={'is_update':'True','original_memories':['old'],'memory_content':'Jane became a senior software engineer at Acme Corporation'}
        q={'question':'What role?','answer':'Senior engineer','evidence':[{'memory_content':'Jane is senior software engineer working at Acme Corporation','memory_type':'x'}]}
        user={'uuid':'u','persona_info':'Name: Jane','sessions':[{'memory_points':[p],'dialogue':[{'role':'user','content':'I became a senior engineer.'}],'questions':[q]}]}
        rows=batch_semantic_halu.user_candidates(user,1,set())
        self.assertEqual(rows[0]['source']['official_qa']['evidence'],q['evidence'])
        self.assertEqual(rows[0]['source']['original_memory_point'],p)
