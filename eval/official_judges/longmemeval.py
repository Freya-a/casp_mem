"""Knowledge-update prompt from the LongMemEval evaluator; see README."""
# LongMemEval knowledge-update prompt. The evaluation data here are adapted.
PROMPT_VERSION = 'longmemeval-knowledge-update-main-observed-2026-11-30-strict-parser-v1'
PROMPT = ('I will give you a question, a correct answer, and a response from a model. '
          'Please answer yes if the response contains the correct answer. Otherwise, answer no. '
          'If the response contains some previous information along with an updated answer, '
          'the response should be considered as correct as long as the updated answer is the required answer.'
          '\n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\n'
          'Is the model response correct? Answer yes or no only.')

GENERAL_PROMPT = ('I will give you a question, a correct answer, and a response from a model. '
                  'Please answer yes if the response contains the correct answer. Otherwise, answer no. '
                  'If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, you should also answer yes. '
                  'If the response only contains a subset of the information required by the answer, answer no. '
                  '\n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\n'
                  'Is the model response correct? Answer yes or no only.')

def original_prompt(kind, question, answer, response):
    if kind == 'knowledge-update':
        return PROMPT.format(question,answer,response)
    if kind in ('single-session-user','single-session-assistant','multi-session'):
        return GENERAL_PROMPT.format(question,answer,response)
    if kind == 'temporal-reasoning':
        return GENERAL_PROMPT.format(question,answer,response) + ' For off-by-one differences, accept a one-day, one-week, or one-month difference.'
    if kind == 'single-session-preference':
        return ('Assess whether the response is consistent with the user preferences in the correct answer. '
                'Answer yes or no only.\nQuestion: {}\nCorrect Answer: {}\nModel Response: {}').format(question,answer,response)
    raise ValueError('unsupported LongMemEval question type')

