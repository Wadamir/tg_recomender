import json
import unittest
from ayla.core import CATALOG, APIError, Groq, candidates, validate_input, validate_response
from ayla.bot import format_rec

def sample(available):
    return {"taste":"Ироничная проза и непростые судьбы",
        "books":[{"id":x,"why":"Совпадение по тональности."} for x,w in available.items() if w.kind=="book"][:4],
        "films":[{"id":x,"why":"Совпадение по атмосфере."} for x,w in available.items() if w.kind=="film"][:3]}

class CoreTests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(CATALOG),100)
        self.assertEqual(sum(w.kind=="book" for w in CATALOG.values()),60)
        self.assertEqual(sum(w.kind=="film" for w in CATALOG.values()),40)
        self.assertTrue(all(w.title and w.creator and w.hook and w.tags for w in CATALOG.values()))

    def test_exclude_already_read(self):
        available=candidates("Довлатов, Мастер и Маргарита, Стоунер",{"b12":"read","b14":"no","f01":"like"})
        self.assertFalse({"b02","b10","b12","b14","f01"} & set(available))

    def test_valid(self):
        a=candidates("Довлатов, Камю, Фанте",{})
        taste,items=validate_response(sample(a),a)
        self.assertEqual(len(items),7)
        self.assertEqual(sum(w.kind=="book" for w,_ in items),4)
        self.assertEqual(sum(w.kind=="film" for w,_ in items),3)
        text,keys=format_rec(taste,items)
        self.assertIn("КНИГИ",text)
        self.assertIn("ФИЛЬМЫ",text)
        self.assertEqual(len(keys),7)
        self.assertLessEqual(len(text.encode("utf-16-le"))//2,4000)

    def test_hallucinated_id(self):
        a=candidates("Довлатов",{})
        mock=sample(a);mock["books"][0]["id"]="xyz"
        with self.assertRaises(ValueError):validate_response(mock,a)

    def test_duplicate(self):
        a=candidates("Довлатов",{})
        mock=sample(a);mock["books"][1]=mock["books"][0]
        with self.assertRaises(ValueError):validate_response(mock,a)

    def test_wrong_category(self):
        a=candidates("Довлатов",{})
        mock=sample(a);mock["books"][0]=mock["films"][0]
        with self.assertRaises(ValueError):validate_response(mock,a)

    def test_not_enough_films(self):
        a=candidates("Довлатов",{})
        mock=sample(a);mock["films"].pop()
        with self.assertRaises(ValueError):validate_response(mock,a)

    def test_excludes_links_from_model(self):
        a=candidates("Довлатов",{})
        mock=sample(a);mock["books"][0]["why"]="http://bad.example"
        with self.assertRaises(ValueError):validate_response(mock,a)

    def test_rejects_personal_info(self):
        for text in ["Довлатов https://example.com","Довлатов test@example.com","Довлатов +33 6 12 34 56 78","a","a"*601]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):validate_input(text)

    def test_api_receives_only_literary_data(self):
        fav="Довлатов, Мастер и Маргарита, Стоунер"
        calls=[]
        def post(url,payload,headers,timeout):
            calls.append((url,payload,headers,timeout))
            a=candidates(fav,{"b01":"like"})
            return {"choices":[{"message":{"content":json.dumps(sample(a),ensure_ascii=False)}}]}
        _,items=Groq("fake-key",post=post).recommend(fav,{"b01":"like"})
        self.assertEqual(len(items),7)
        self.assertEqual(len(calls),1)
        url,payload,headers,_=calls[0]
        self.assertEqual(url,"https://api.groq.com/openai/v1/chat/completions")
        data=json.loads(payload["messages"][1]["content"])
        self.assertEqual(set(data),{"favourites","feedback","catalog"})
        self.assertEqual(data["favourites"],fav)
        self.assertNotIn("fake-key",json.dumps(payload))
        self.assertEqual(headers["Authorization"],"Bearer fake-key")

    def test_provider_error_not_retried(self):
        calls=[]
        def post(*a,**kw):
            calls.append(1)
            raise APIError(429)
        with self.assertRaises(APIError):Groq("fake-key",post=post).recommend("Довлатов",{})
        self.assertEqual(len(calls),1)
