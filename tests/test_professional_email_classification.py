from __future__ import annotations

import unittest

from app.ai.local_filter import (
    classify_email,
    classify_professional_notification,
    detect_specific_job_alert,
    normalize_forwarded_subject,
)


class ProfessionalEmailClassificationTests(unittest.TestCase):
    def test_specific_linkedin_job_alert_subjects_are_individual_vacancies(self):
        examples = {
            "ENC: Software Developer at Intelex Technologies ULC": (
                "Intelex Technologies ULC",
                "Software Developer",
            ),
            "ENC: You may be a fit for AMcom Sistemas de Informação’s Pessoa Analista de Dados Júnior role": (
                "AMcom Sistemas de Informação",
                "Pessoa Analista de Dados Júnior",
            ),
            "ENC: AMcom Sistemas de Informação Pessoa Analista de Dados Júnior": (
                "AMcom Sistemas de Informação",
                "Pessoa Analista de Dados Júnior",
            ),
            "ENC: Middle Software Engineer (Java) job at Exadel - Actively recruiting": (
                "Exadel",
                "Middle Software Engineer (Java)",
            ),
        }
        for subject, expected in examples.items():
            with self.subTest(subject=subject):
                hint = detect_specific_job_alert(subject, "forwarder@example.com")
                self.assertIsNotNone(hint)
                self.assertEqual((hint["company"], hint["position"]), expected)
                self.assertIsNone(classify_email(subject, "forwarder@example.com"))

    def test_invitation_is_professional_notification_not_vacancy(self):
        subject = "ENC: You have 1 new invitation"
        self.assertEqual(normalize_forwarded_subject(subject), "You have 1 new invitation")
        self.assertEqual(
            classify_professional_notification(subject, "forwarder@example.com"),
            "Convite de conexão do LinkedIn",
        )
        self.assertIsNone(detect_specific_job_alert(subject, "forwarder@example.com"))

    def test_generic_job_digest_is_not_promoted_without_a_specific_role(self):
        subject = "ENC: Your weekly job alert is ready"
        self.assertIsNone(detect_specific_job_alert(subject, "forwarder@example.com"))

    def test_travel_promotion_is_unrelated_and_not_a_professional_notification(self):
        subject = "Promoção de passagens aéreas"
        self.assertEqual(
            classify_email(subject, "offers@example.com"),
            "Marketing explícito",
        )
        self.assertIsNone(classify_professional_notification(subject, "offers@example.com"))
        self.assertIsNone(detect_specific_job_alert(subject, "offers@example.com"))


if __name__ == "__main__":
    unittest.main()
