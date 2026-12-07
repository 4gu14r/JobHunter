import unittest

from app.applications.data_preservation import (
    decide_field_action,
    decide_resume_action,
    format_month_for_control,
    values_equivalent,
)


class DataPreservationTests(unittest.TestCase):
    def test_state_abbreviation_and_full_name_are_equivalent(self):
        self.assertTrue(values_equivalent("Estado", "Distrito Federal", "DF"))
        self.assertEqual(decide_field_action("Estado", "DF", "Distrito Federal"), "keep")

    def test_accent_and_case_differences_are_equivalent(self):
        self.assertTrue(values_equivalent("Cidade", "BRASILIA", "Brasília"))

    def test_phone_with_country_prefix_is_equivalent(self):
        self.assertTrue(
            values_equivalent("Telefone", "+55 (61) 98419-8901", "61984198901")
        )

    def test_existing_matching_resume_is_kept(self):
        self.assertEqual(
            decide_field_action(
                "Currículo",
                "Curriculo_Joao_Victor_Administrativo.pdf",
                "Curriculo_Joao_Victor_Administrativo.pdf",
            ),
            "keep",
        )

    def test_missing_resume_is_uploaded(self):
        self.assertEqual(decide_resume_action("", "correct.pdf"), "upload")

    def test_unknown_existing_resume_is_not_deleted_automatically(self):
        self.assertEqual(
            decide_resume_action("Curriculo-joa (1).pdf", "correct.pdf"),
            "verify_before_replacing",
        )

    def test_blank_field_is_filled(self):
        self.assertEqual(decide_field_action("Cidade", "", "Brasília"), "fill")

    def test_different_field_is_marked_for_correction(self):
        self.assertEqual(decide_field_action("Cidade", "Goiânia", "Brasília"), "correct")

    def test_salary_formatting_is_equivalent(self):
        self.assertTrue(values_equivalent("Pretensão salarial", "3.500", "3500,00"))

    def test_month_control_uses_year_month(self):
        self.assertEqual(format_month_for_control("2021-03", "month"), "2021-03")

    def test_month_year_text_control_uses_brazilian_format(self):
        self.assertEqual(
            format_month_for_control("2021-03", "text", "MM/AAAA"),
            "03/2021",
        )

    def test_full_date_is_not_invented_from_month_only(self):
        self.assertIsNone(format_month_for_control("2021-03", "date"))
        self.assertIsNone(format_month_for_control("2021-03", "text", "DD/MM/AAAA"))


if __name__ == "__main__":
    unittest.main()
