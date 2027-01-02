defmodule Copi.CardMigration do
  alias Copi.Repo
  alias Copi.Cornucopia.Card
  import Ecto.Query

  @supported_mapping_editions ["ecommerce", "webapp", "masvs", "mobileapp", "mlsec"]

  def add_cards_to_database(nil, nil) do
    raise ArgumentError, "at least one of cards_file_path or mappings_file_path must be provided"
  end

  def add_cards_to_database(cards_file_path, mappings_file_path) do
    {:ok, _} =
      Repo.transaction(fn ->
        if cards_file_path do
          populate_cards(cards_file_path)
        end

        if mappings_file_path do
          map_cards(mappings_file_path)
        end
      end)

    :ok
  end

  defp populate_cards(path) do
    case YamlElixir.read_from_file(path) do
      {:ok, cards} ->
        edition = cards["meta"]["edition"]
        language = cards["meta"]["language"]
        version = to_string(cards["meta"]["version"])
        for suit <- cards["suits"] do
          for card <- suit["cards"] do
            value = to_string(card["value"])
            card_exists = Repo.get_by(Card, category: suit["name"], value: value, edition: edition, language: language, version: version)

            if card_exists  do
                # nothing
            else
              misc = if Map.has_key?(card, "misc"), do: card["misc"], else: ""
              url = if Map.has_key?(card, "url"), do: card["url"], else: ""

              Repo.insert!(%Card{
                edition: edition,
                language: language,
                version: version,
                category: suit["name"],
                suit_id: suit["id"],
                value: value,
                description: card["desc"],
                misc: misc,
                external_id: card["id"],
                url: url
              })
            end
          end
        end

      {:error, error} ->
        raise error
    end
  end

  def map_cards(path) do
    case YamlElixir.read_from_file(path) do
      {:ok, raw_cards} ->
        cards = require_map!(raw_cards, "root")
        meta = require_map!(Map.get(cards, "meta"), "meta")
        validate_mapping_component!(meta)
        edition = meta["edition"] |> require_non_empty_string!("meta.edition") |> validate_mapping_edition!()
        language_scope = parse_mapping_language!(meta["language"])
        version = parse_version!(meta["version"])
        suits = require_non_empty_list!(cards, "suits", "suits")

        {:ok, _} =
          Repo.transaction(fn ->
            for raw_suit <- suits do
              suit = require_map!(raw_suit, "suit")
              suit_cards = require_non_empty_list!(suit, "cards", "suit.cards")

              for raw_card <- suit_cards do
                card = require_map!(raw_card, "card")
                biml = parse_biml!(card)
                cards_to_update = cards_for_mapping(edition, version, language_scope, suit["name"], card)

                for this_card <- cards_to_update do
                  changeset =
                    case edition do
                      ed when ed in ["ecommerce", "webapp"] ->
                        Ecto.Changeset.change(this_card,
                          owasp_scp: set_mappings_for_card(card["owasp_scp"], "owasp_scp"),
                          owasp_devguide: set_mappings_for_card(card["owasp_dev_guide"], "owasp_dev_guide"),
                          owasp_asvs: set_mappings_for_card(card["owasp_asvs"], "owasp_asvs"),
                          owasp_masvs: [],
                          owasp_mastg: [],
                          owasp_appsensor: set_mappings_for_card(card["owasp_appsensor"], "owasp_appsensor"),
                          capec: set_mappings_for_card(card["capec"], "capec"),
                          safecode: set_mappings_for_card(card["safecode"], "safecode")
                        )

                      ed when ed in ["masvs", "mobileapp"] ->
                        Ecto.Changeset.change(this_card,
                          owasp_scp: [],
                          owasp_devguide: [],
                          owasp_asvs: [],
                          owasp_masvs: set_mappings_for_card(card["owasp_masvs"], "owasp_masvs"),
                          owasp_mastg: set_mappings_for_card(card["owasp_mastg"], "owasp_mastg"),
                          owasp_appsensor: [],
                          capec: set_mappings_for_card(card["capec"], "capec"),
                          safecode: set_mappings_for_card(card["safecode"], "safecode")
                        )

                      "mlsec" ->
                        Ecto.Changeset.change(this_card,
                          biml: biml,
                          owasp_scp: [],
                          owasp_devguide: [],
                          owasp_asvs: [],
                          owasp_masvs: [],
                          owasp_mastg: [],
                          owasp_appsensor: [],
                          capec: [],
                          safecode: []
                        )
                    end

                  Repo.update!(changeset)
                end
              end
            end
          end)

        :ok

      {:error, error} ->
        raise error
    end
  end

  defp cards_for_mapping(edition, version, language_scope, suit_name, card) do
    base_query = base_mapping_query(edition, version, suit_name, card)

    scoped_query =
      case language_scope do
        :all ->
          base_query

        {:language, downcased_lang} ->
          from c in base_query, where: fragment("lower(?)", c.language) == ^downcased_lang
      end

    case Repo.all(scoped_query) do
      [] -> raise Ecto.NoResultsError, queryable: scoped_query
      cards -> cards
    end
  end

  defp base_mapping_query(edition, version, suit_name, card) do
    case Map.fetch(card, "id") do
      {:ok, id} when is_binary(id) ->
        external_id = require_non_empty_string!(id, "card id")

        from c in Card,
          where: c.external_id == ^external_id and c.edition == ^edition and c.version == ^version

      {:ok, _invalid_id} ->
        raise ArgumentError, "mapping card id must be a non-empty string"

      :error ->
        category = require_non_empty_string!(suit_name, "suit name")
        value = parse_legacy_value!(card["value"])

        from c in Card,
          where:
            c.category == ^category and c.value == ^value and c.edition == ^edition and
              c.version == ^version
    end
  end

  defp validate_mapping_component!(meta) do
    case Map.fetch(meta, "component") do
      :error ->
        :ok

      {:ok, component} when is_binary(component) ->
        if String.downcase(String.trim(component)) == "mappings" do
          :ok
        else
          raise ArgumentError, "mapping YAML meta.component must be \"mappings\""
        end

      {:ok, _invalid} ->
        raise ArgumentError, "mapping YAML meta.component must be \"mappings\""
    end
  end

  defp validate_mapping_edition!(edition) when edition in @supported_mapping_editions, do: edition

  defp validate_mapping_edition!(edition) do
    raise ArgumentError, "unsupported mapping YAML meta.edition: #{inspect(edition)}"
  end

  defp parse_mapping_language!(language) when is_binary(language) do
    trimmed = require_non_empty_string!(language, "meta.language")

    if String.upcase(trimmed) == "ALL" do
      :all
    else
      {:language, String.downcase(trimmed)}
    end
  end

  defp parse_mapping_language!(_language) do
    raise ArgumentError, "mapping YAML meta.language must be a non-empty string"
  end

  defp parse_version!(version) when is_binary(version) do
    require_non_empty_string!(version, "meta.version")
  end

  defp parse_version!(version) when is_integer(version) or is_float(version) do
    to_string(version)
  end

  defp parse_version!(_version) do
    raise ArgumentError, "mapping YAML meta.version must be present"
  end

  defp parse_legacy_value!(value) when is_binary(value) do
    require_non_empty_string!(value, "card value")
  end

  defp parse_legacy_value!(value) when is_integer(value) or is_float(value) do
    to_string(value)
  end

  defp parse_legacy_value!(_value) do
    raise ArgumentError, "legacy mapping card without id must specify a non-empty value"
  end

  defp parse_biml!(card) do
    case Map.get(card, "biml") do
      nil -> ""
      value when is_binary(value) -> value
      value when is_integer(value) or is_float(value) -> to_string(value)
      other -> raise ArgumentError, "mapping YAML biml must be a string, got: #{inspect(other)}"
    end
  end

  defp require_map!(value, _field_name) when is_map(value), do: value

  defp require_map!(_value, field_name) do
    raise ArgumentError, "mapping YAML #{field_name} must be a map"
  end

  defp require_non_empty_list!(parent, key, field_name) do
    case Map.fetch(parent, key) do
      {:ok, list} when is_list(list) and list != [] ->
        list

      _ ->
        raise ArgumentError, "mapping YAML #{field_name} must be a non-empty list"
    end
  end

  defp require_non_empty_string!(value, field_name) when is_binary(value) do
    case String.trim(value) do
      "" -> raise ArgumentError, "mapping YAML #{field_name} must be a non-empty string"
      trimmed -> trimmed
    end
  end

  defp require_non_empty_string!(_value, field_name) do
    raise ArgumentError, "mapping YAML #{field_name} must be a non-empty string"
  end

  defp set_mappings_for_card(nil, _field_name), do: []

  defp set_mappings_for_card(mappings, field_name) when is_list(mappings) do
    Enum.map(mappings, fn
      item when is_binary(item) or is_integer(item) or is_float(item) ->
        to_string(item)

      other ->
        raise ArgumentError, "mapping YAML #{field_name} entries must be strings or numbers, got: #{inspect(other)}"
    end)
  end

  defp set_mappings_for_card(_other, field_name) do
    raise ArgumentError, "mapping YAML #{field_name} must be a list"
  end
end
