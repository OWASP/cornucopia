defmodule Copi.CardMigrationTest do
  use Copi.DataCase, async: true

  alias Copi.CardMigration
  alias Copi.Cornucopia.Card

  defp write_tmp_yaml!(prefix, contents) do
    path = Path.join(System.tmp_dir!(), "#{prefix}-#{System.unique_integer([:positive])}.yaml")
    File.write!(path, contents)
    on_exit(fn -> File.rm(path) end)
    path
  end

  describe "map_cards/1" do
    test "attaches language=ALL mappings to both English and translated cards by external_id" do
      en_deck =
        write_tmp_yaml!("mobileapp-en", """
        meta:
          edition: mobileapp
          component: cards
          language: EN
          version: "9.1"
        suits:
          - id: "PC"
            name: "Platform & Code"
            cards:
              - id: "PCJ"
                value: "J"
                desc: "English Jack description"
        """)

      hi_deck =
        write_tmp_yaml!("mobileapp-hi", """
        meta:
          edition: mobileapp
          component: cards
          language: hi
          version: "9.1"
        suits:
          - id: "PC"
            name: "प्लेटफ़ॉर्म और कोड"
            cards:
              - id: "PCJ"
                value: "J"
                desc: "हिन्दी विवरण"
        """)

      ru_deck =
        write_tmp_yaml!("mobileapp-ru", """
        meta:
          edition: mobileapp
          component: cards
          language: ru
          version: "9.1"
        suits:
          - id: "PC"
            name: "Платформа и код"
            cards:
              - id: "PCJ"
                value: "В"
                desc: "Русское описание"
        """)

      mappings =
        write_tmp_yaml!("mobileapp-mappings", """
        meta:
          edition: mobileapp
          component: mappings
          language: ALL
          version: 9.1
        suits:
          - id: "PC"
            name: "Platform & Code"
            cards:
              - id: "PCJ"
                value: "J"
                owasp_masvs: ["MASVS-PLATFORM-3"]
                owasp_mastg: ["0289", "0290"]
                capec: [37, 498]
                safecode: ["-"]
        """)

      CardMigration.add_cards_to_database(en_deck, nil)
      CardMigration.add_cards_to_database(hi_deck, nil)
      CardMigration.add_cards_to_database(ru_deck, mappings)

      for lang <- ["EN", "hi", "ru"] do
        card = Repo.get_by!(Card, edition: "mobileapp", version: "9.1", language: lang, external_id: "PCJ")
        assert card.owasp_masvs == ["MASVS-PLATFORM-3"]
        assert card.owasp_mastg == ["0289", "0290"]
        assert card.capec == ["37", "498"]
        assert card.safecode == ["-"]
      end
    end

    test "updates only the target language row (case-insensitively) when meta.language is specific" do
      en_deck =
        write_tmp_yaml!("mlsec-en", """
        meta:
          edition: mlsec
          component: cards
          language: EN
          version: "9.2"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                desc: "English MLSec card"
        """)

      hi_deck =
        write_tmp_yaml!("mlsec-hi", """
        meta:
          edition: mlsec
          component: cards
          language: hi
          version: "9.2"
        suits:
          - id: "EMR"
            name: "मॉडल जोखिम"
            cards:
              - id: "EMR2"
                value: "2"
                desc: "हिन्दी MLSec कार्ड"
        """)

      hi_mappings =
        write_tmp_yaml!("mlsec-hi-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: HI
          version: "9.2"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "eval:5:catastrophic forgetting"
        """)

      CardMigration.add_cards_to_database(en_deck, nil)
      CardMigration.add_cards_to_database(hi_deck, nil)
      CardMigration.add_cards_to_database(nil, hi_mappings)

      en_card = Repo.get_by!(Card, edition: "mlsec", version: "9.2", language: "EN", external_id: "EMR2")
      hi_card = Repo.get_by!(Card, edition: "mlsec", version: "9.2", language: "hi", external_id: "EMR2")

      assert is_nil(en_card.biml)
      assert hi_card.biml == "eval:5:catastrophic forgetting"

      missing_lang_mappings =
        write_tmp_yaml!("mlsec-fr-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: fr
          version: "9.2"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "eval:5:catastrophic forgetting"
        """)

      assert_raise Ecto.NoResultsError, fn ->
        CardMigration.map_cards(missing_lang_mappings)
      end
    end

    test "falls back to category and stringified value when a legacy mapping entry omits id" do
      legacy_deck =
        write_tmp_yaml!("legacy-mobile-deck", """
        meta:
          edition: mobileapp
          component: cards
          language: en
          version: "9.3"
        suits:
          - id: "PC"
            name: "Platform & Code"
            cards:
              - id: "PC2"
                value: 2
                desc: "Legacy card"
        """)

      legacy_mappings =
        write_tmp_yaml!("legacy-mobile-mappings", """
        meta:
          edition: mobileapp
          component: mappings
          language: ALL
          version: "9.3"
        suits:
          - name: "Platform & Code"
            cards:
              - value: 2
                owasp_masvs: ["PLATFORM-3"]
                owasp_mastg: ["TEST-0010"]
                capec: [37]
        """)

      CardMigration.add_cards_to_database(legacy_deck, legacy_mappings)

      card = Repo.get_by!(Card, edition: "mobileapp", version: "9.3", language: "en", external_id: "PC2")
      assert card.owasp_masvs == ["PLATFORM-3"]
      assert card.owasp_mastg == ["TEST-0010"]
      assert card.capec == ["37"]
      assert card.safecode == []
    end

    test "populates webapp mappings (including owasp_dev_guide) onto English and translated cards" do
      en_webapp =
        write_tmp_yaml!("webapp-en", """
        meta:
          edition: webapp
          component: cards
          language: en
          version: "9.4"
        suits:
          - id: "VE"
            name: "DATA VALIDATION & ENCODING"
            cards:
              - id: "VE2"
                value: "2"
                desc: "English VE2"
        """)

      hi_webapp =
        write_tmp_yaml!("webapp-hi", """
        meta:
          edition: webapp
          component: cards
          language: hi
          version: "9.4"
        suits:
          - id: "VE"
            name: "डेटा सत्यापन और एन्कोडिंग"
            cards:
              - id: "VE2"
                value: "2"
                desc: "हिन्दी VE2"
        """)

      webapp_mappings =
        write_tmp_yaml!("webapp-mappings", """
        meta:
          edition: webapp
          component: mappings
          language: ALL
          version: "9.4"
        suits:
          - id: "VE"
            name: "DATA VALIDATION & ENCODING"
            cards:
              - id: "VE2"
                value: "2"
                owasp_scp: [69, 107]
                owasp_dev_guide: ["SC1", "SC2"]
                owasp_asvs: ["2.4.1", "4.3.2"]
                owasp_appsensor: ["HT1"]
                capec: [54, 113]
                safecode: [4, 23]
        """)

      CardMigration.add_cards_to_database(en_webapp, nil)
      CardMigration.add_cards_to_database(hi_webapp, webapp_mappings)

      for lang <- ["en", "hi"] do
        card = Repo.get_by!(Card, edition: "webapp", version: "9.4", language: lang, external_id: "VE2")
        assert card.owasp_scp == ["69", "107"]
        assert card.owasp_devguide == ["SC1", "SC2"]
        assert card.owasp_asvs == ["2.4.1", "4.3.2"]
        assert card.owasp_appsensor == ["HT1"]
        assert card.capec == ["54", "113"]
        assert card.safecode == ["4", "23"]
      end
    end

    test "rejects missing or blank meta.language and present blank/null card ids without partial updates" do
      deck =
        write_tmp_yaml!("atomic-mlsec-deck", """
        meta:
          edition: mlsec
          component: cards
          language: hi
          version: "9.5"
        suits:
          - id: "EMR"
            name: "मॉडल जोखिम"
            cards:
              - id: "EMR2"
                value: "2"
                desc: "Card 2"
              - id: "EMR3"
                value: "3"
                desc: "Card 3"
        """)

      CardMigration.add_cards_to_database(deck, nil)

      missing_lang =
        write_tmp_yaml!("missing-lang-mappings", """
        meta:
          edition: mlsec
          component: mappings
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "should-not-apply"
        """)

      blank_lang =
        write_tmp_yaml!("blank-lang-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: "   "
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "should-not-apply"
        """)

      assert_raise ArgumentError, ~r/meta\.language/, fn ->
        CardMigration.map_cards(missing_lang)
      end

      assert_raise ArgumentError, ~r/meta\.language/, fn ->
        CardMigration.map_cards(blank_lang)
      end

      partial_blank_id =
        write_tmp_yaml!("partial-blank-id-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: hi
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "first-card-update"
              - id: "   "
                value: "3"
                biml: "invalid-blank-id"
        """)

      assert_raise ArgumentError, ~r/card id/, fn ->
        CardMigration.map_cards(partial_blank_id)
      end

      assert is_nil(Repo.get_by!(Card, edition: "mlsec", version: "9.5", language: "hi", external_id: "EMR2").biml)

      null_id =
        write_tmp_yaml!("null-id-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: hi
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: null
                value: "2"
                biml: "invalid-null-id"
        """)

      assert_raise ArgumentError, ~r/card id/, fn ->
        CardMigration.map_cards(null_id)
      end

      partial_missing_row =
        write_tmp_yaml!("partial-missing-row-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: hi
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "first-card-update"
              - id: "EMR999"
                value: "9"
                biml: "nonexistent-card"
        """)

      error =
        assert_raise Ecto.NoResultsError, fn ->
          CardMigration.map_cards(partial_missing_row)
        end

      assert Exception.message(error) =~ "lower("
      assert is_nil(Repo.get_by!(Card, edition: "mlsec", version: "9.5", language: "hi", external_id: "EMR2").biml)

      all_scope_missing_row =
        write_tmp_yaml!("all-scope-missing-row-mappings", """
        meta:
          edition: mlsec
          component: mappings
          language: ALL
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "first-card-update"
              - id: "EMR999"
                value: "9"
                biml: "nonexistent-card"
        """)

      assert_raise Ecto.NoResultsError, fn ->
        CardMigration.map_cards(all_scope_missing_row)
      end

      assert is_nil(Repo.get_by!(Card, edition: "mlsec", version: "9.5", language: "hi", external_id: "EMR2").biml)

      cards_component_file =
        write_tmp_yaml!("wrong-component-cards", """
        meta:
          edition: mlsec
          component: cards
          language: hi
          version: "9.5"
        suits:
          - id: "EMR"
            name: "मॉडल जोखिम"
            cards:
              - id: "EMR2"
                value: "2"
                desc: "Card deck accidentally passed to map_cards"
        """)

      assert_raise ArgumentError, ~r/meta\.component/, fn ->
        CardMigration.map_cards(cards_component_file)
      end

      misspelled_suit_cards =
        write_tmp_yaml!("misspelled-suit-cards-mappings", """
        meta:
          edition: mlsec
          language: ALL
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "applied-before-malformed-suit"
          - id: "EDR"
            name: "Dataset Risk"
            crads:
              - id: "EDR2"
                value: "2"
                biml: "typo-key"
        """)

      assert_raise ArgumentError, ~r/suit\.cards/, fn ->
        CardMigration.map_cards(misspelled_suit_cards)
      end

      assert is_nil(Repo.get_by!(Card, edition: "mlsec", version: "9.5", language: "hi", external_id: "EMR2").biml)

      componentless_legacy =
        write_tmp_yaml!("componentless-legacy-mappings", """
        meta:
          edition: mlsec
          language: ALL
          version: "9.5"
        suits:
          - id: "EMR"
            name: "Model Risk"
            cards:
              - id: "EMR2"
                value: "2"
                biml: "componentless-ok"
        """)

      assert :ok == CardMigration.map_cards(componentless_legacy)
      assert Repo.get_by!(Card, edition: "mlsec", version: "9.5", language: "hi", external_id: "EMR2").biml ==
               "componentless-ok"
    end

    test "migrates webapp (1.22..3.0) and mobileapp 2.0 mappings onto English and Hindi decks without touching unmapped cards" do
      for ver <- ["1.22", "2.0", "2.1", "2.2"] do
        ve2 = Repo.get_by!(Card, edition: "webapp", version: ver, language: "EN", external_id: "VE2")
        assert ve2.owasp_asvs != []
        assert ve2.capec != []
        assert ve2.safecode != []
      end

      ve2_22 = Repo.get_by!(Card, edition: "webapp", version: "2.2", language: "EN", external_id: "VE2")
      assert "SC1" in ve2_22.owasp_devguide

      joker_22 = Repo.get_by!(Card, edition: "webapp", version: "2.2", language: "EN", external_id: "JOA")
      assert is_nil(joker_22.owasp_asvs)
      assert joker_22.owasp_devguide == []

      for lang <- ["en", "hi"] do
        ve2 = Repo.get_by!(Card, edition: "webapp", version: "3.0", language: lang, external_id: "VE2")
        assert "2.4.1" in ve2.owasp_asvs
        assert "SC1" in ve2.owasp_devguide
        assert "54" in ve2.capec
        assert "4" in ve2.safecode

        joker = Repo.get_by!(Card, edition: "webapp", version: "3.0", language: lang, external_id: "JOA")
        assert "1.1.1" in joker.owasp_asvs
        assert joker.owasp_devguide == ["-"]
      end

      for lang <- ["EN", "hi"] do
        pc2 = Repo.get_by!(Card, edition: "mobileapp", version: "2.0", language: lang, external_id: "PC2")
        assert "MASVS-PLATFORM-3" in pc2.owasp_masvs
        assert "0289" in pc2.owasp_mastg
        assert "37" in pc2.capec
        assert pc2.safecode == ["-"]

        joker = Repo.get_by!(Card, edition: "mobileapp", version: "2.0", language: lang, external_id: "JOAM")
        assert joker.owasp_masvs == []
        assert joker.capec == ["-"]
      end

      assert_raise ArgumentError, fn ->
        CardMigration.add_cards_to_database(nil, nil)
      end
    end
  end
end
