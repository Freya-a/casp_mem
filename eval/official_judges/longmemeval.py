"""Knowledge-update prompt from the LongMemEval evaluator; see README."""
# LongMemEval knowledge-update prompt. The evaluation data here are adapted.
PROMPT_VERSION = 'longmemeval-knowledge-update-main-observed-2026-11-30-strict-parser-v1'
PROMPT = ('I will give you a question, a correct answer, and a response from a model. '
          'Please answer yes if the response contains the correct answer. Otherwise, answer no. '
          'If the response contains some previous information along with an updated answer, '
          'the response should be considered as correct as long as the updated answer is the required answer.'
          '\n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\n'
          'Is the model response correct? Answer yes or no only.')

