"""Lender AI proposals and research notes: citations, capital checks and no automatic edits."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import ai
from backend import lender
from backend import model
from backend import server
from tests.test_model import bank_company

GROWTH_QUOTE = 'Management expects advances growth of 18 percent next year with disciplined underwriting.'
CREDIT_QUOTE = 'We guide credit cost to 1.0 percent of average advances next year.'
NIM_QUOTE = 'We guide net interest margin to 3.5 percent of average total assets next year.'
PAGE = '\n'.join((GROWTH_QUOTE, CREDIT_QUOTE, NIM_QUOTE))


def driver(key, base, bull, bear, quote):
    return {'key': key, 'from': 'documents',
            **{case: {'start': x, 'end': None} for case, x in (('base', base), ('bull', bull), ('bear', bear))},
            'reasoning': 'Management states the outlook in the cited quote.', 'outside_history': 'Management states this figure.',
            'doc': 'D1', 'page': 1, 'quote': quote}


def note_reply():
    return {'headline': 'Loan expansion and capital discipline shape the lender outlook',
            'thesis': [
                {'head': 'Underwriting governs expansion', 'text': 'Loan growth follows the approved outlook while underwriting remains a monitorable.', 'refs': ['in_adv_growth']},
                {'head': 'Capital must support distributions', 'text': 'Dividend policy should be considered alongside forecast capital issuance.', 'refs': ['capital_raised']},
                {'head': 'Profitability anchors book valuation', 'text': 'The residual-income approach depends on returns earned on opening book equity.', 'refs': ['roe_t']}],
            'priced_in': 'Compare market-implied RoE with the base steady-state return.',
            'risks': [{'text': 'Credit losses may weaken profitability.', 'refs': ['in_credit_cost']}],
            'bull_trigger': 'Stronger net interest income with controlled costs would support value.',
            'bear_trigger': 'Rising provisions would weaken returns.',
            'what_to_watch': ['Monitor asset quality and capital issuance at the next results.']}


class LenderAiTests(unittest.TestCase):
    def setUp(self):
        self.company = bank_company()
        self.scenarios = {s: {k: {'start': v, 'end': None} for k, v in lender.defaults(self.company['hist']).items()}
                          for s in model.SCENARIOS}
        self.report = {'id': 'a' * 12, 'file': 'bank-call.pdf', 'year': 'FY2026', 'kind': 'transcript', 'pages': 1}
        self.body = {'company': server.Company.model_validate(self.company).model_dump(mode='json'),
                     'n': 5, 'scenarios': self.scenarios, 'reports': [self.report]}
        self.client = TestClient(server.app)

    def draft(self, drivers):
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps({'drivers': drivers})), \
                patch('backend.server.report_pages', return_value=[(PAGE, PAGE)]):
            response = self.client.post('/api/assumptions/draft', json=self.body)
            self.assertEqual(response.status_code, 200, response.text)
            return {p['field']: p for p in response.json()['proposals']}

    def test_history_fallback_and_scenario_directions(self):
        before = copy.deepcopy(self.body)
        with patch('backend.ai.llm', side_effect=AssertionError('No AI for history defaults')):
            response = self.client.post('/api/assumptions/draft', json={**self.body, 'reports': []})
        self.assertEqual(response.status_code, 200, response.text)
        props = {p['field']: p for p in response.json()['proposals']}
        self.assertEqual(set(props), set(lender.KEYS))
        self.assertTrue(all(p['from_history'] for p in props.values()))
        self.assertLess(props['credit_cost']['value']['bull']['start'], props['credit_cost']['value']['base']['start'])
        self.assertEqual(self.body, before)

    def test_cited_drivers_rechecked_without_ai_or_model_edits(self):
        before = copy.deepcopy(self.body)
        props = self.draft([driver('adv_growth', 18, 21, 15, GROWTH_QUOTE),
                            driver('credit_cost', 1, 0.75, 1.25, CREDIT_QUOTE),
                            driver('nim', 3.5, 3.65, 3.35, NIM_QUOTE)])
        for key in ('adv_growth', 'credit_cost', 'nim'):
            self.assertEqual(props[key]['status'], 'proposed', props[key]['checks'])
        with patch('backend.ai.llm', side_effect=AssertionError('Accepting must not call AI')), \
                patch('backend.server.report_pages', return_value=[(PAGE, PAGE)]):
            response = self.client.post('/api/assumptions/check', json={**self.body, 'proposals': [props['adv_growth']]})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['proposals'][0]['status'], 'proposed')
            self.assertEqual(self.client.post('/api/project', json=self.body).status_code, 200)
        self.assertEqual(self.body, before)

    def test_wrong_quote_ratio_basis_and_case_order_rejected(self):
        props = self.draft([driver('credit_cost', 1, 1.5, 0.5, CREDIT_QUOTE),
                            driver('adv_growth', 18, 21, 15, 'An invented source sentence with 18 percent loan growth.'),
                            driver('nim', 3.5, 3.65, 3.35, 'We guide net interest margin to 3.5 percent next year.')])
        self.assertEqual({p['status'] for p in props.values() if not p['from_history']}, {'rejected'})
        self.assertTrue(any(c['name'] == 'Lender denominator matches' and c['pass'] is False for c in props['nim']['checks']))
        huge = self.draft([driver('adv_growth', 1000, 1100, 900, GROWTH_QUOTE)])['adv_growth']
        self.assertEqual(huge['status'], 'rejected')

    def test_payout_capital_check(self):
        ctx = server._draft_ctx(server.DraftRequest.model_validate(self.body))
        quote = 'We guide dividend payout of 80 percent of profit next year.'
        value = {s: {'start': 0.8, 'end': None} for s in model.SCENARIOS}
        checks = ai.assumption_checks('payout', 'pct', value, [], {'page': 1, 'quote': quote, 'pages': [(quote, quote)],
                                      'sent': [1], 'file': 'bank-call.pdf'}, 'Management states the payout.',
                                      'Management states the payout.', {**ctx, 'range': None,
                                      'project': ('FY2027E', [{'raised': 100.0, 'dividend': 80.0}])})
        self.assertTrue(any(c['name'] == 'Payout vs capital' and c['pass'] is False for c in checks))

    def test_ratio_denominator_must_be_local_and_unambiguous(self):
        ctx = server._draft_ctx(server.DraftRequest.model_validate(self.body))
        quotes = [('nim', 'We guide NIM to 3.5 percent on average interest earning assets; total assets will grow steadily.'),
                  ('credit_cost', 'Average total assets grow while loan growth improves; credit cost is 1.0 percent.'),
                  ('nim', 'We guide NIM to 3.5 percent on average total assets and interest-earning assets.')]
        quotes.append(('nim', 'We guide NIM to 3.5 percent next year. Average total assets grow steadily.'))
        for key, quote in quotes:
            value = {s: {'start': 0.035 if key == 'nim' else 0.01, 'end': None} for s in model.SCENARIOS}
            checks = ai.assumption_checks(key, 'pct', value, [], {'page': 1, 'quote': quote, 'pages': [(quote, quote)],
                                          'sent': [1], 'file': 'bank-call.pdf'}, None, 'Management states the outlook.',
                                          {**ctx, 'range': None})
            self.assertTrue(any(c['name'] == 'Lender denominator matches' and c['pass'] is False for c in checks), quote)

    def test_rejected_batch_driver_cannot_hide_payout_capital_need(self):
        req = server.DraftRequest.model_validate(self.body)
        ctx = server._draft_ctx(req)
        base = {k: v.model_dump() for k, v in req.scenarios['base'].items()}
        base['adv_growth'] = {'start': 1.0, 'end': None}
        payout_quote = 'We guide dividend payout of 80 percent of profit next year.'
        growth = driver('adv_growth', 0, 3, -3, 'A missing sentence about loan growth of zero percent.')
        payout = driver('payout', 80, 80, 80, payout_quote)
        report = server.Report.model_validate(self.report)
        proposals = server._checked([(growth, report, [1], [(payout_quote, payout_quote)]),
                                     (payout, report, [1], [(payout_quote, payout_quote)])], ctx, base)
        self.assertEqual(proposals[0]['status'], 'rejected')
        self.assertEqual(proposals[1]['status'], 'rejected', proposals[1]['checks'])
        self.assertTrue(any(c['name'] == 'Payout vs capital' and c['pass'] is False for c in proposals[1]['checks']))
        with patch('backend.server._consistency', return_value=None):
            failed = server._checked([(payout, report, [1], [(payout_quote, payout_quote)])], ctx, base)[0]
        self.assertEqual(failed['status'], 'rejected')

    def test_lender_note_facts_checks_and_staleness(self):
        doc = server.ModelDoc.model_validate({'version': 6, **self.body})
        original = doc.model_dump()
        name, facts, cites = server._thesis_facts(doc)
        self.assertIn('lender_model', facts)
        self.assertIn('ke', facts)
        self.assertIn('implied_roe', facts)
        self.assertNotIn('wacc', facts)
        self.assertNotIn('growth', facts)
        prompt = ai.thesis_prompt(name, facts, cites)
        self.assertIn('Do not describe an FCFF DCF', prompt)
        self.assertNotIn('what CMP implies (reverse DCF)', prompt)
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(note_reply())):
            response = self.client.post('/api/note/write', json=doc.model_dump(mode='json'))
        self.assertEqual(response.status_code, 200, response.text)
        written = response.json()
        self.assertEqual(written['status'], 'written', written['checks'])
        self.assertEqual(doc.model_dump(), original)
        self.assertEqual(written['inputs_hash'], server.inputs_hash(doc))
        doc.scenarios['base']['nim'].start += 0.001
        self.assertNotEqual(written['inputs_hash'], server.inputs_hash(doc))
        bad = note_reply()
        bad['thesis'][0]['text'] = 'Loan growth is 99.9 percent under the approved outlook.'
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(bad)):
            rejected = self.client.post('/api/note/write', json=doc.model_dump(mode='json')).json()
        self.assertEqual(rejected['status'], 'rejected')
        self.assertEqual(rejected['rounds'], 2)
        self.assertTrue(any(c['name'] == 'Numbers match' and c['pass'] is False for c in rejected['checks']))
        wrong_model = note_reply()
        wrong_model['priced_in'] = 'WACC and reverse DCF drive the lender outlook.'
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(wrong_model)):
            rejected = self.client.post('/api/note/write', json=doc.model_dump(mode='json')).json()
        self.assertEqual(rejected['status'], 'rejected')
        self.assertTrue(any(c['name'] == 'Lender valuation terminology' and c['pass'] is False for c in rejected['checks']))

    def test_approved_lender_input_citation_is_revalidated_in_note(self):
        prop = self.draft([driver('adv_growth', 18, 21, 15, GROWTH_QUOTE)])['adv_growth']
        prop['status'] = 'approved'
        body = copy.deepcopy(self.body)
        body['scenarios']['base']['adv_growth'] = prop['value']['base']
        doc = server.ModelDoc.model_validate({'version': 6, **body, 'proposals': [prop],
                                             'assumption_sources': {'base': {'adv_growth': prop['id']}}})
        _, facts, cites = server._thesis_facts(doc)
        self.assertIn('approved document proposal', facts['in_adv_growth'])
        self.assertEqual(cites['C1']['quote'], GROWTH_QUOTE)
        reply = note_reply()
        reply['thesis'][0]['text'] = GROWTH_QUOTE
        reply['thesis'][0]['refs'] = ['C1']
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(reply)), \
                patch('backend.server.report_pages', return_value=[(PAGE, PAGE)]):
            result = self.client.post('/api/note/write', json=doc.model_dump(mode='json')).json()
        self.assertEqual(result['status'], 'written', result['checks'])
        with patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(reply)), \
                patch('backend.server.report_pages', return_value=[('Unrelated page', 'Unrelated page')]):
            result = self.client.post('/api/note/write', json=doc.model_dump(mode='json')).json()
        self.assertEqual(result['status'], 'rejected')
        self.assertTrue(any(c['name'] == 'Quotes on page' and c['pass'] is False for c in result['checks']))

    def test_filing_answer_can_offer_a_checked_lender_driver(self):
        reply = {'answer': GROWTH_QUOTE, 'citations': [{'doc': 'D1', 'page': 1, 'quote': GROWTH_QUOTE}],
                 'driver': {'key': 'adv_growth', 'value': 18, 'citation': 0}}
        with tempfile.TemporaryDirectory() as tmp, patch('backend.server.MODELS', Path(tmp)), \
                patch('backend.ai.available', return_value=True), patch('backend.ai.llm', return_value=json.dumps(reply)), \
                patch('backend.server.report_pages', return_value=[(PAGE, PAGE)]):
            result = self.client.post('/api/ask', json={**self.body, 'slug': 'test-bank',
                                      'question': 'What advances growth does management guide?'})
        self.assertEqual(result.status_code, 200, result.text)
        proposal = result.json()['answer']['proposal']
        self.assertEqual(proposal['field'], 'adv_growth')
        self.assertEqual(proposal['status'], 'proposed', proposal['checks'])
        self.assertAlmostEqual(proposal['value']['base']['start'], 0.18)


if __name__ == '__main__':
    unittest.main()
