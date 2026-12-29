import unittest
from unittest.mock import Mock
from ayla.bot import Bot, Config
from ayla.core import APIError, Groq

class TestPreflight(unittest.TestCase):
    def setUp(self):
        self.tg=Mock(); self.tg.call.side_effect=[{'is_bot':True},{'url':''}]
        self.llm=Mock(); self.llm.check_available.return_value=True
        self.bot=Bot(None,None,self.tg,self.llm)

    def test_passes_without_polling_or_inference(self):
        with self.assertLogs('ayla',level='INFO') as captured:
            self.bot.preflight()
        self.assertIn('preflight=OK', '\n'.join(captured.output))
        self.assertEqual(self.tg.call.call_count,2)
        self.tg.updates.assert_not_called(); self.tg.send.assert_not_called()
        self.llm.recommend.assert_not_called()

    def test_groq_403_blocks_startup(self):
        self.llm.check_available.side_effect=APIError(403)
        with self.assertLogs('ayla',level='INFO') as captured:
            with self.assertRaisesRegex(RuntimeError,'bot not started'):self.bot.run()
        self.assertIn('groq=FAIL status=403','\n'.join(captured.output))
        self.tg.updates.assert_not_called()

    def test_webhook_blocks_and_not_logged(self):
        self.tg.call.side_effect=[{'is_bot':True},{'url':'https://example.test/SECRET'}]
        with self.assertLogs('ayla',level='INFO') as captured:
            with self.assertRaises(RuntimeError): self.bot.preflight()
        self.assertNotIn('SECRET','\n'.join(captured.output))
        self.llm.check_available.assert_called_once()

    def test_telegram_failure_still_checks_groq(self):
        self.tg.call.side_effect=APIError(401)
        with self.assertLogs('ayla',level='INFO') as captured:
            with self.assertRaises(RuntimeError):self.bot.preflight()
        self.assertIn('telegram=FAIL status=401','\n'.join(captured.output))
        self.llm.check_available.assert_called_once()

    def test_missing_model_blocks(self):
        self.llm.check_available.return_value=False
        with self.assertRaises(RuntimeError):self.bot.preflight()

    def test_model_listing_never_infers(self):
        get=Mock(return_value={'data':[{'id':'openai/gpt-oss-120b'}]}); post=Mock()
        g=Groq('fake-key',post=post,get_models=get)
        self.assertTrue(g.check_available()); post.assert_not_called()
        self.assertEqual(get.call_args.kwargs['timeout'],15)

    def test_malformed_model_listing(self):
        with self.assertRaises(APIError):Groq('fake',get_models=lambda *a,**k: {'raw':'secret'}).check_available()

    def test_api_error_sanitizes_non_numeric_status(self):
        err=APIError('secret-token')
        self.assertEqual(err.status,0);self.assertNotIn('secret-token',str(err))

    def test_config_error_does_not_repeat_value(self):
        with self.assertRaisesRegex(ValueError,'PILOT_MAX_TESTERS must be an integer'):
            Config.from_env({'TELEGRAM_BOT_TOKEN':'123456789:abcdeFGHIJKLMNOPQRST1234567','GROQ_API_KEY':'fake-test-key-123456','PILOT_INVITE_CODE':'only_test_123','PILOT_MAX_TESTERS':'sensitivevalue'})
