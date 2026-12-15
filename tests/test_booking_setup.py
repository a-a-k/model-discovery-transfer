import unittest
from unittest.mock import Mock,patch

import requests

from study.booking_setup import prepare_contacts
from study.fixtures import ContactServerError,request


class SetupTest(unittest.TestCase):
    @patch("study.booking_setup.save")
    def test_replaces_unconfirmed_contact_only(self,save):
        f=Mock(namespace="study")
        f.register_ticket_user.return_value=("fresh","test")
        f.item.return_value={"user":"fresh","document":"new"}
        build=Mock(side_effect=[{"op":"search"},requests.ReadTimeout()])
        rows=prepare_contacts(f,"control",["search","reserve"],build,"date",{1:("initial","test")})
        self.assertEqual(rows,[{"op":"search"},f.item.return_value])
        f.item.assert_called_once_with("reserve","study/control/1/new-contact","date",("fresh","test"))
        self.assertEqual(save.call_args.args[1]["incidents"][0]["replacement"],"ready")

    @patch("study.booking_setup.save")
    def test_second_failure_stops(self,save):
        f=Mock(namespace="study",user="one")
        f.register_ticket_user.return_value=("fresh","test")
        f.item.side_effect=ContactServerError(503)
        with self.assertRaises(ContactServerError):
            prepare_contacts(f,"warm-1",["reserve"],Mock(side_effect=ContactServerError(500)),"date",{})
        f.item.assert_called_once()
        self.assertEqual(save.call_args.args[1]["prepared"],0)

    @patch("study.booking_setup.save")
    def test_no_recovery_on_other_errors(self,save):
        f=Mock()
        with self.assertRaises(ValueError):
            prepare_contacts(f,"fault",["reserve"],Mock(side_effect=ValueError()),"date",{})
        f.register_ticket_user.assert_not_called()

    @patch("study.fixtures.requests.request")
    def test_only_contact_server_error(self,http):
        http.return_value=Mock(status_code=500,ok=False)
        with self.assertRaises(ContactServerError):
            request("POST","/api/v1/contactservice/contacts",{})
        http.return_value.json.return_value={"msg":"bad"}
        with self.assertRaisesRegex(RuntimeError,"/other"):
            request("POST","/other",{})
