"""Offline tests. Run from the repo root with PYTHONPATH=src and httpx + PyYAML installed."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

with patch.dict(os.environ, {"API_KEY": "test-only", "CORS_ORIGINS": "https://client.example"}, clear=True), \
        patch("boto3.client"), patch("tiktoken.get_encoding"):
    from api import auth
    from api.app import app
    from api.routers import model


class CredentialTests(unittest.TestCase):
    def test_missing_or_blank_key_fails_closed(self):
        for env in ({}, {"API_KEY": ""}, {"API_KEY": "  "}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                with self.assertRaises(RuntimeError):
                    auth._load_api_key()

    def test_parameter_store_takes_precedence(self):
        env = {"API_KEY": "ignored", "API_KEY_PARAM_NAME": "unit-test"}
        with patch.dict(os.environ, env, clear=True), patch("boto3.client") as client:
            get = client.return_value.get_parameter
            get.return_value = {"Parameter": {"Value": "from-ssm"}}
            self.assertEqual(auth._load_api_key(), b"from-ssm")
            get.assert_called_once_with(Name="unit-test", WithDecryption=True)
            get.return_value = {"Parameter": {"Value": ""}}
            with self.assertRaises(RuntimeError):
                auth._load_api_key()

    def test_secret_must_be_valid_even_with_env_key(self):
        env = {"API_KEY": "ignored", "API_KEY_SECRET_ARN": "unit-test"}
        with patch.dict(os.environ, env, clear=True), patch("boto3.client") as client:
            get = client.return_value.get_secret_value
            get.return_value = {"SecretString": '{"api_key":"from-secret"}'}
            self.assertEqual(auth._load_api_key(), b"from-secret")
            for response in ({}, {"SecretString": "invalid"}, {"SecretString": '{"api_key":null}'}):
                get.return_value = response
                with self.assertRaises(RuntimeError):
                    auth._load_api_key()

    def test_bearer_auth_and_health(self):
        with TestClient(app) as client, patch.object(model.chat_model, "list_models", return_value=[]) as models:
            self.assertEqual(client.get("/health").status_code, 200)
            url = "/api/v1/models"
            self.assertEqual(client.get(url).status_code, 401)
            self.assertEqual(client.get(url, headers={"Authorization": "Bearer incorrect"}).status_code, 401)
            models.assert_not_called()
            self.assertEqual(client.get(url, headers={"Authorization": "Bearer test-only"}).status_code, 200)

    def test_cors_limits_origins(self):
        with TestClient(app) as client:
            for origin, allowed in [("https://client.example", True), ("https://other.example", False)]:
                response = client.options("/api/v1/models", headers={
                    "Origin": origin, "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "Authorization",
                })
                self.assertEqual(response.headers.get("access-control-allow-origin"), origin if allowed else None)


class DeploymentTests(unittest.TestCase):
    def test_https_only(self):
        directory = Path(__file__).resolve().parents[1] / "deployment"
        for filename in ("BedrockProxy.template", "BedrockProxyFargate.template"):
            with self.subTest(filename=filename):
                doc = yaml.safe_load((directory / filename).read_text())
                resources = doc["Resources"].values()
                listeners = [r["Properties"] for r in resources if r["Type"].endswith("::Listener")]
                self.assertEqual(len(listeners), 1)
                self.assertEqual(listeners[0]["Protocol"], "HTTPS")
                self.assertEqual(listeners[0]["Port"], 443)
                self.assertEqual(listeners[0]["Certificates"], [{"CertificateArn": {"Ref": "CertificateArn"}}])
                public = [rule for r in resources for rule in r.get("Properties", {}).get("SecurityGroupIngress", [])
                          if rule.get("CidrIp") == "0.0.0.0/0"]
                self.assertEqual([(r["FromPort"], r["ToPort"]) for r in public], [(443, 443)])
                endpoint = doc["Outputs"]["APIBaseUrl"]["Value"]["Fn::Sub"]
                self.assertEqual(endpoint, "https://${ApiDomainName}/api/v1")
                self.assertNotIn("Default", doc["Parameters"]["ImageDigest"])
                images = [r["Properties"]["Code"]["ImageUri"] for r in resources
                          if r["Type"] == "AWS::Lambda::Function"]
                images += [c["Image"] for r in resources if r["Type"] == "AWS::ECS::TaskDefinition"
                           for c in r["Properties"]["ContainerDefinitions"]]
                self.assertEqual(len(images), 1)
                self.assertIn("${ImageRepository}@${ImageDigest}", images[0]["Fn::Sub"])
