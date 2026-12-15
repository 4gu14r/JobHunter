import unittest

from app.profile.field_interpreter import (
    rank_city_options,
    rank_location_options,
    rank_state_options,
    resolve_profile_field,
    split_candidate_name,
)


class CandidateFieldInterpreterTests(unittest.TestCase):
    def test_compound_first_name_is_preserved(self):
        parts = split_candidate_name({"full_name": "João Vitor Aguiar Copes"})
        self.assertEqual(parts["first_name"], "João Vitor")
        self.assertEqual(parts["last_name"], "Aguiar Copes")

    def test_first_and_last_name_fields_are_not_duplicated(self):
        candidate = {"full_name": "João Vitor Aguiar Copes"}
        first = resolve_profile_field(candidate, label="Primeiro nome")
        last = resolve_profile_field(candidate, label="Último nome")
        self.assertEqual(first["value"], "João Vitor")
        self.assertEqual(last["value"], "Aguiar Copes")

    def test_full_name_field_returns_full_name(self):
        result = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            label="Nome completo",
        )
        self.assertEqual(result["value"], "João Vitor Aguiar Copes")

    def test_explicit_profile_name_parts_take_precedence(self):
        parts = split_candidate_name({
            "full_name": "João Vitor Aguiar Copes",
            "first_name": "João Vitor",
            "last_name": "Aguiar Copes",
        })
        self.assertEqual(parts["first_name"], "João Vitor")
        self.assertEqual(parts["last_name"], "Aguiar Copes")

    def test_brasilia_df_is_selected_not_brasilia_de_minas(self):
        result = rank_location_options(
            city="Brasília",
            state="Distrito Federal",
            country="Brasil",
            options=[
                {"label": "Brasília de Minas - MG", "value": "1"},
                {"label": "Brasília - Distrito Federal", "value": "2"},
            ],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "2")

    def test_same_city_without_matching_state_is_not_selected(self):
        result = rank_location_options(
            city="Brasília",
            state="Distrito Federal",
            options=["Brasília de Minas - MG", "Brasília - Goiás"],
        )
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(result["value"], "")

    def test_ambiguous_exact_matches_require_review(self):
        result = rank_location_options(
            city="Brasília",
            state="DF",
            options=["Brasília - DF", "Brasília, Distrito Federal"],
        )
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["value"], "")

    def test_combined_region_without_separator_matches_city_and_state(self):
        result = rank_location_options(
            city="Brasília",
            state="Distrito Federal",
            options=["Brasília de Minas - MG", "Brasília Distrito Federal"],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "Brasília Distrito Federal")

    def test_city_only_dropdown_uses_exact_city_not_similar_name(self):
        result = rank_city_options(
            city="Brasília",
            state="Distrito Federal",
            options=["Brasília de Minas - MG", "Brasília"],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "Brasília")

    def test_city_only_dropdown_parses_city_and_state_without_separator(self):
        result = rank_city_options(
            city="Brasília",
            state="Distrito Federal",
            options=["Brasília Distrito Federal", "Brasília de Minas MG"],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "Brasília Distrito Federal")

    def test_city_only_dropdown_prefers_matching_state_metadata(self):
        result = rank_city_options(
            city="Brasília",
            state="Distrito Federal",
            options=["Brasília", "Brasília - DF"],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "Brasília - DF")

    def test_city_only_dropdown_rejects_explicit_wrong_state(self):
        result = rank_city_options(
            city="Brasília",
            state="Distrito Federal",
            options=[
                {"label": "Brasília - MG", "value": "1"},
                {"label": "Belo Horizonte - MG", "value": "2"},
            ],
        )
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(result["value"], "")

    def test_separate_state_dropdown_matches_df(self):
        result = rank_state_options(
            state="Distrito Federal",
            options=["MG", "DF", "GO"],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["value"], "DF")

    def test_separate_state_dropdown_rejects_ambiguous_aliases(self):
        result = rank_state_options(
            state="Distrito Federal",
            options=["DF", "Distrito Federal"],
        )
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["value"], "")

    def test_camel_case_form_attributes_are_understood(self):
        first = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            name="firstName",
        )
        last = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            name="lastName",
        )
        self.assertEqual(first["value"], "João Vitor")
        self.assertEqual(last["value"], "Aguiar Copes")

    def test_explicit_autocomplete_disambiguates_generic_name_label(self):
        result = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            label="Nome",
            autocomplete="given-name",
        )
        self.assertEqual(result["field_type"], "first_name")
        self.assertEqual(result["value"], "João Vitor")

    def test_conflicting_explicit_name_signals_are_not_guessed(self):
        result = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            label="Primeiro nome",
            autocomplete="family-name",
        )
        self.assertEqual(result["field_type"], "unknown")
        self.assertEqual(result["value"], "")

    def test_contact_and_address_fields_are_resolved_from_profile(self):
        candidate = {
            "full_name": "João Vitor Aguiar Copes",
            "phone": "+55 61 99999-0000",
            "location": {
                "city": "Brasília",
                "state": "Distrito Federal",
                "country": "Brasil",
            },
            "address_details": {
                "address": "QNN 00",
                "neighborhood": "Ceilândia Sul",
                "postal_code": "72200-000",
            },
        }
        self.assertEqual(resolve_profile_field(candidate, label="Telefone")["value"], "+55 61 99999-0000")
        self.assertEqual(resolve_profile_field(candidate, autocomplete="address-level2")["value"], "Brasília")
        self.assertEqual(resolve_profile_field(candidate, autocomplete="address-level1")["value"], "Distrito Federal")
        self.assertEqual(resolve_profile_field(candidate, label="CEP")["value"], "72200-000")
        self.assertEqual(resolve_profile_field(candidate, label="Bairro")["value"], "Ceilândia Sul")
        self.assertEqual(resolve_profile_field(candidate, label="Endereço")["value"], "QNN 00")

    def test_marital_status_is_not_mapped_to_geographic_state(self):
        result = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes", "location": {"state": "Distrito Federal"}},
            label="Estado civil",
        )
        self.assertEqual(result["field_type"], "unknown")
        self.assertEqual(result["value"], "")

    def test_unknown_field_is_not_guessed(self):
        result = resolve_profile_field(
            {"full_name": "João Vitor Aguiar Copes"},
            label="Nome da mãe",
        )
        self.assertEqual(result["field_type"], "unknown")
        self.assertEqual(result["value"], "")


if __name__ == "__main__":
    unittest.main()
