import io
import json
import sys
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def wav_bytes(rate=16000,channels=1,seconds=.1):
    out=io.BytesIO()
    with wave.open(out,'wb') as f:
        f.setnchannels(channels);f.setsampwidth(2);f.setframerate(rate)
        f.writeframes(b'\x00\x00'*int(rate*seconds)*channels)
    return out.getvalue()


class PCValidationTests(unittest.TestCase):
    def test_backend_error_sentence_is_not_a_successful_answer(self):
        from pc_ai import PCAI, BackendError
        from unittest.mock import patch
        service=PCAI(None,'correct-hash')
        response=SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:{'answer':'Xin lỗi, hệ thống đang gặp sự cố khi tạo câu trả lời. Vui lòng thử lại sau.'})
        with patch('pc_ai.requests.post',return_value=response):
            with self.assertRaises(BackendError): service.chat('Hỏi BHXH')

    def test_database_outage_is_shown_instead_of_no_answer(self):
        from pc_ai import PCAI, BackendError
        from backend_guard import DATABASE_DOWN_MESSAGE
        from unittest.mock import patch
        service=PCAI(None,'correct-hash')
        response=SimpleNamespace(status_code=500,json=lambda:{'success':False,'error':DATABASE_DOWN_MESSAGE})
        with patch('pc_ai.requests.post',return_value=response):
            with self.assertRaises(BackendError) as caught: service.chat('Mức đóng BHXH tự nguyện?')
        self.assertEqual(str(caught.exception),DATABASE_DOWN_MESSAGE)

    def test_wake_starts_new_robot_session(self):
        from pc_ai import PCAI
        from unittest.mock import patch
        service = PCAI(None, 'correct-hash')
        first = service.session
        heard = {'text': 'xin chào', 'needs_repeat': False}
        with patch.object(service, 'transcribe', side_effect=lambda data: heard):
            service.wake(b'')
            self.assertEqual(service.session, first)
            heard = {'text': 'Hi Emily', 'needs_repeat': False}
            self.assertTrue(service.wake(b'')['detected'])
        self.assertNotEqual(service.session, first)
        self.assertRegex(service.session, r'^[0-9a-f]{16}$')

    def rag_service(self):
        from pc_ai import PCAI
        from unittest.mock import patch
        service=PCAI(None,'correct-hash'); sent=[]
        def post(url,json,timeout):
            sent.append(json['text'])
            return SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:{'answer':'Trả lời ngắn.'})
        return service,sent,patch('pc_ai.requests.post',side_effect=post)

    def test_chat_sends_session_and_raw_text(self):
        from pc_ai import PCAI
        from unittest.mock import patch
        service = PCAI(None, 'correct-hash')
        response = SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                                   json=lambda: {'answer': 'Trả lời ngắn.'})
        with patch('pc_ai.requests.post', return_value=response) as post:
            service.chat('Lao động nữ sinh con được nghỉ bao lâu?')
            result = service.chat('Còn chồng thì sao?')
        self.assertEqual(post.call_args.kwargs['json'], {'text': 'Còn chồng thì sao?', 'session': f'robot-{service.session}'})
        self.assertEqual(result['question'], 'Còn chồng thì sao?')

    def test_follow_up_question_is_sent_without_client_history(self):
        service,sent,posting=self.rag_service()
        with posting:
            service.chat('Lao động nữ sinh con được nghỉ bao lâu?')
            result=service.chat('Còn chồng thì sao?')
        self.assertEqual(sent[1],'Còn chồng thì sao?')
        self.assertEqual(result['question'],sent[1])

    def test_speech_uses_precision_from_each_rag_reply(self):
        from unittest.mock import Mock, patch
        from pc_ai import PCAI
        service = PCAI(None, 'test')
        body = {'answer': 'Số tiền khoảng 1.234.568 đồng.'}
        response = Mock(status_code=200)
        response.json.side_effect = [dict(body, exact_amounts=True), body]
        with patch('pc_ai.requests.post', return_value=response):
            exact = ' '.join(service.chat('Tôi được bao nhiêu tiền?')['chunks'])
            legacy = ' '.join(service.chat('Còn tiền của chồng tôi?')['chunks'])
        self.assertIn('năm trăm sáu mươi tám đồng', exact)
        self.assertNotIn('năm trăm sáu mươi tám đồng', legacy)

    def test_old_conversation_is_not_used_for_follow_ups(self):
        from unittest.mock import patch
        service,sent,posting=self.rag_service()
        with posting, patch('pc_ai.time.monotonic',side_effect=[0,500]):
            service.chat('Lao động nữ sinh con được nghỉ bao lâu?')
            service.chat('Còn chồng thì sao?')
        self.assertEqual(sent[1],'Còn chồng thì sao?')

    def test_follow_up_after_small_talk_is_sent_without_client_history(self):
        service,sent,posting=self.rag_service()
        with posting:
            service.chat('Lao động nữ sinh con được nghỉ bao lâu?')
            service.chat('Cảm ơn bạn nhé')
            service.chat('Còn chồng thì sao?')
        self.assertEqual(sent[-1],'Còn chồng thì sao?')

    def test_filler_audio_is_prepared_once_and_rotates(self):
        from pc_ai import PCAI, FILLERS
        service=PCAI(None,'correct-hash'); spoken=[]
        service.speak=lambda text: spoken.append(text) or text.encode()
        self.assertIsNone(service.filler())
        service.prepare_fillers()
        self.assertEqual(spoken,list(FILLERS))
        self.assertEqual([service.filler() for _ in FILLERS],[t.encode() for t in FILLERS])

    def test_filler_preparation_survives_tts_errors(self):
        from pc_ai import PCAI
        service=PCAI(None,'correct-hash')
        service.speak=lambda text: (_ for _ in ()).throw(ValueError('TTS chưa sẵn sàng'))
        service.prepare_fillers()
        self.assertIsNone(service.filler())

    def test_repeated_text_reuses_synthesized_audio(self):
        from pc_ai import PCAI
        from unittest.mock import patch
        service=PCAI(None,'correct-hash')
        health=SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'voice_sha256':'correct-hash'})
        audio=SimpleNamespace(raise_for_status=lambda:None,headers={'Content-Type':'application/octet-stream'},content=b'\x01\x00'*240)
        with patch('pc_ai.requests.get',return_value=health), patch('pc_ai.requests.post',return_value=audio) as post:
            first=service.speak('Câu đã duyệt.'); second=service.speak('Câu đã duyệt.'); service.speak('Câu khác.')
        self.assertEqual(first,second)
        self.assertEqual(post.call_count,2)

    # Âm giả 24 kHz: "tiếng" là sóng sin, "lặng" là 0. ASR giả nghe theo độ dài âm.
    @staticmethod
    def _audio(*parts):
        import numpy as np
        out=[]
        for kind,seconds in parts:
            n=int(24000*seconds)
            out.append(np.sin(np.arange(n)*.2)*8000 if kind=='tiếng' else np.zeros(n))
        return np.concatenate(out).astype('<i2').tobytes()

    def _speak(self,text,audios,hear,service=None,calls=1):
        """Gọi speak với TTS giả trả lần lượt `audios`; `hear(giây)` là chữ ASR nghe được."""
        from unittest.mock import patch
        from pc_ai import PCAI
        from asr import Transcript
        import requests
        service=service or PCAI(object(),'correct-hash')
        health=SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'voice_sha256':'correct-hash'})
        audios=list(audios); made=[]
        def post(*a,**kw):
            item=audios.pop(0); made.append(item)
            if item is None or isinstance(item,int):
                code=502 if item is None else item
                def fail(): raise requests.HTTPError(str(code),response=SimpleNamespace(status_code=code))
                return SimpleNamespace(raise_for_status=fail,headers={},content=b'')
            return SimpleNamespace(raise_for_status=lambda:None,headers={'Content-Type':'application/octet-stream'},content=item)
        def recognize(model,pcm):
            text=hear(len(pcm)/32000)
            if isinstance(text,Exception): raise text
            return Transcript(text,-.2,.01,False)
        with patch('pc_ai.requests.get',return_value=health), patch('pc_ai.requests.post',side_effect=post), \
             patch('pc_ai.recognize',side_effect=recognize) as asr:
            results=[service.speak(text) for _ in range(calls)]
        return results[-1],made,asr

    @staticmethod
    def _seconds(wav):
        with wave.open(io.BytesIO(wav),'rb') as f: return f.getnframes()/24000

    def test_babbling_tail_after_a_pause_is_cut_off(self):
        # XTTS hay đọc thêm đuôi vô nghĩa sau câu ngắn; người nghe robot nghe thấy cả đuôi đó.
        tail=self._audio(('tiếng',1.2),('lặng',.25),('tiếng',1.0))
        hear=lambda s: 'bạn bao nhiêu tuổi nghỉ sức' if s>1.6 else 'bạn bao nhiêu tuổi'
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[tail],hear)
        self.assertEqual(len(made),1)
        self.assertTrue(1.2<self._seconds(audio)<1.6,self._seconds(audio))

    def test_tail_without_a_pause_is_regenerated(self):
        stuck=self._audio(('tiếng',2.4)); clean=self._audio(('tiếng',1.2))
        hear=lambda s: 'bạn bao nhiêu tuổi nghỉ sức' if s>1.6 else 'bạn bao nhiêu tuổi'
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[stuck,clean],hear)
        self.assertEqual(len(made),2)
        self.assertAlmostEqual(self._seconds(audio),1.2,places=2)

    def test_cut_that_loses_the_last_word_is_not_used(self):
        cut_early=self._audio(('tiếng',1.2),('lặng',.25),('tiếng',1.0)); clean=self._audio(('tiếng',1.3))
        hear=lambda s: {True:'bạn bao nhiêu tuổi nghỉ sức'}.get(s>1.6) or ('bạn bao nhiêu tuổi' if abs(s-1.3)<.01 else 'bạn bao nhiêu')
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[cut_early,clean],hear)
        self.assertEqual(len(made),2)
        self.assertAlmostEqual(self._seconds(audio),1.3,places=2)

    def test_one_extra_heard_word_is_not_a_tail(self):
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[self._audio(('tiếng',1.5))],lambda s:'bạn bao nhiêu tuổi à')
        self.assertEqual(len(made),1)
        self.assertAlmostEqual(self._seconds(audio),1.5,places=2)

    def test_long_speech_is_not_listened_back(self):
        text=' '.join(['bảo hiểm xã hội']*5)+'.'
        audio,made,asr=self._speak(text,[self._audio(('tiếng',4))],lambda s:'')
        self.assertEqual(len(made),1)
        asr.assert_not_called()

    def test_audio_still_tailed_after_three_tries_is_spoken_but_not_cached(self):
        stuck=self._audio(('tiếng',2.4))
        hear=lambda s:'bạn bao nhiêu tuổi nghỉ sức'
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[stuck]*6,hear,calls=2)
        self.assertEqual(len(made),6)
        self.assertAlmostEqual(self._seconds(audio),2.4,places=2)

    def test_listen_back_failure_keeps_the_audio(self):
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[self._audio(('tiếng',1.5))],lambda s:RuntimeError('ASR bận'))
        self.assertEqual(len(made),1)
        self.assertAlmostEqual(self._seconds(audio),1.5,places=2)

    def test_tts_server_error_is_tried_again(self):
        audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[None,self._audio(('tiếng',1.3))],lambda s:'bạn bao nhiêu tuổi')
        self.assertEqual(len(made),2)
        self.assertAlmostEqual(self._seconds(audio),1.3,places=2)

    def test_tts_client_error_is_not_retried(self):
        # Lỗi 4xx (vd. câu quá dài) tạo lại vẫn lỗi; chỉ làm robot chờ lâu hơn.
        import requests
        with self.assertRaises(requests.HTTPError):
            self._speak('Bạn bao nhiêu tuổi?',[400,self._audio(('tiếng',1.3))],lambda s:'bạn bao nhiêu tuổi')

    def test_slow_tts_stops_retrying_after_the_time_budget(self):
        # Rà soát 29/11: 3 lần tạo chậm vượt hạn 70 giây của gateway, robot im rồi lỗi.
        from unittest.mock import patch
        clock=[0.0]
        def hear(seconds):
            clock[0]+=31
            return 'bạn bao nhiêu tuổi nghỉ sức' if seconds>1.6 else 'bạn bao nhiêu tuổi'
        stuck=self._audio(('tiếng',2.4)); clean=self._audio(('tiếng',1.2))
        with patch('pc_ai.time.monotonic',side_effect=lambda:clock[0]):
            audio,made,asr=self._speak('Bạn bao nhiêu tuổi?',[stuck,clean],hear)
        self.assertEqual(len(made),1)
        self.assertAlmostEqual(self._seconds(audio),2.4,places=2)

    def test_only_valid_bounded_mono_16k_audio_is_accepted(self):
        from pc_ai import decode_wav
        self.assertEqual(len(decode_wav(wav_bytes())),3200)
        for bad in (b'bad',wav_bytes(rate=24000),wav_bytes(channels=2),wav_bytes(seconds=31),wav_bytes(seconds=0),wav_bytes()[:-1]):
            with self.subTest(size=len(bad)):
                with self.assertRaises(ValueError): decode_wav(bad)

    def test_silence_does_not_become_a_question(self):
        from pc_ai import PCAI
        service=PCAI(SimpleNamespace(transcribe=lambda *a,**kw: self.fail('Không gọi model với silence')), 'unused')
        result=service.transcribe(wav_bytes())
        self.assertTrue(result['needs_repeat'])
        self.assertEqual(result['text'],'')

    def test_wrong_loaded_voice_is_rejected(self):
        from pc_ai import PCAI
        from unittest.mock import patch
        service=PCAI(None,'correct-hash')
        response=SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'voice_sha256':'old-hash'})
        with patch('pc_ai.requests.get',return_value=response):
            with self.assertRaises(ValueError): service.speak('Xin chào.')


class PCHTTPTests(unittest.TestCase):
    def setUp(self):
        from pc_ai import make_server
        class Service:
            def status(self): return {'voice':'Giọng nữ mới','tts_ready':True,'rag_ready':True}
            def transcribe(self,data): return {'text':'Tôi đóng bảo hiểm','needs_repeat':False}
            def chat(self,text): return {'answer':'Quyền lợi bảo hiểm xã hội.','chunks':['Quyền lợi bảo hiểm xã hội.'],'sources':[]}
            def speak(self,text): return wav_bytes(rate=24000)
            def filler(self): return self.filler_audio
            filler_audio=None
        self.server=make_server(Service(),port=0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
    def post(self,path,data,**headers):
        return urlopen(Request(self.url+path,data=data,headers=headers),timeout=3)
    def test_chat_returns_visible_answer_and_speech_chunks(self):
        with self.post('/api/chat',json.dumps({'text':'Tôi có quyền lợi gì?'}).encode(),**{'Content-Type':'application/json'}) as response:
            data=json.load(response)
        self.assertEqual(data['answer'],'Quyền lợi bảo hiểm xã hội.')
        self.assertEqual(data['chunks'],['Quyền lợi bảo hiểm xã hội.'])
    def test_wrong_json_shapes_and_blank_questions_are_rejected(self):
        for payload in ([],{'text':[]},{'text':'   '},{'text':'a'*1201}):
            with self.subTest(payload=str(payload)[:25]):
                with self.assertRaises(HTTPError) as error:
                    self.post('/api/chat',json.dumps(payload).encode())
                self.assertEqual(error.exception.code,400)
    def test_reply_is_sent_after_the_lock_is_released(self):
        # Gửi phản hồi trước khi nhả khoá: client hỏi tiếp ngay sau câu lỗi 400 nhận nhầm 429 "AI đang xử lý".
        states = []
        handler_type = self.server.RequestHandlerClass
        original = handler_type.reply
        chat = self.server.locks['/api/chat']

        def reply(handler, code, *args, **kwargs):
            free = sum(chat.acquire(blocking=False) for _ in range(2))
            for _ in range(free):
                chat.release()
            states.append((code, free, self.server.locks['/api/tts'].locked()))
            return original(handler, code, *args, **kwargs)

        handler_type.reply = reply
        try:
            with self.assertRaises(HTTPError):
                self.post('/api/chat', json.dumps({'text': '   '}).encode())
            with self.post('/api/chat', b'{"text":"hello"}') as response:
                self.assertEqual(response.status, 200)
            with self.post('/api/tts', b'{"text":"hello"}') as response:
                self.assertEqual(response.status, 200)
        finally:
            handler_type.reply = original
        self.assertEqual(states, [(400, 2, False), (200, 2, False), (200, 2, False)])
    def test_cross_origin_and_rebound_hosts_are_rejected(self):
        for headers in ({'Origin':'https://example.com'},{'Host':'example.com'}):
            with self.assertRaises(HTTPError) as error:
                self.post('/api/chat',b'{"text":"hello"}',**headers)
            self.assertEqual(error.exception.code,403)
    def test_busy_model_rejects_extra_work(self):
        chat = self.server.locks['/api/chat']
        with chat, chat:
            with self.assertRaises(HTTPError) as error:
                self.post('/api/chat',b'{"text":"hello"}')
            self.assertEqual(error.exception.code,429)
    def test_tts_not_blocked_by_slow_chat(self):
        # R3 (29/11): chat chậm giữ khoá chung nên câu báo chậm của robot nhận 429 và robot im lặng.
        chat = self.server.locks['/api/chat']
        with chat, chat:
            with self.post('/api/tts',b'{"text":"hello"}') as response: self.assertEqual(response.status,200)
    def test_tts_failure_is_json_and_does_not_break_next_request(self):
        import requests
        self.server.service.speak=lambda text: (_ for _ in ()).throw(requests.Timeout())
        with self.assertRaises(HTTPError) as error: self.post('/api/tts',b'{"text":"hello"}')
        self.assertEqual(error.exception.code,502)
        self.assertIn('error',json.load(error.exception))
        with self.post('/api/chat',b'{"text":"hello"}') as response: self.assertEqual(response.status,200)
    def test_filler_is_served_without_waiting_for_the_busy_ai(self):
        chat = self.server.locks['/api/chat']
        with chat, chat:
            with urlopen(self.url+'/api/filler',timeout=3) as response: self.assertEqual(response.status,204)
            self.server.service.filler_audio=wav_bytes(rate=24000)
            with urlopen(self.url+'/api/filler',timeout=3) as response:
                self.assertEqual(response.headers['Content-Type'],'audio/wav')
                self.assertEqual(response.read(),wav_bytes(rate=24000))
    def test_tts_returns_playable_wav(self):
        with self.post('/api/tts',b'{"text":"hello"}') as response:
            self.assertEqual(response.headers['Content-Type'],'audio/wav')
            with wave.open(io.BytesIO(response.read()),'rb') as audio:
                self.assertEqual((audio.getframerate(),audio.getnchannels()),(24000,1))
