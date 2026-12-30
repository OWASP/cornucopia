defmodule CopiWeb.GameLive.GameFormHelpers do
  use Gettext, backend: CopiWeb.Gettext

  @companion_prefix "companion"
  @companion_editions ["webapp", "mobileapp"]
  @default_edition "webapp"
  @default_language "en"
  @language_names %{"en" => "English", "hi" => "हिन्दी"}
  @supported_editions ~w(webapp mobileapp eop mlsec cumulus dbd)

  def edition_options do
    [
      {gettext("Cornucopia Web (for web apps and APIs)"), "webapp"},
      {gettext("Cornucopia Mobile (for mobile apps)"), "mobileapp"},
      {gettext("Elevation of Privilege (for cloud platforms, infrastructure, apps, anything!)"), "eop"},
      {gettext("Elevation of MLSec (for machine learning)"), "mlsec"},
      {gettext("OWASP Cumulus (for DevOps and Cloud projects)"), "cumulus"},
      {gettext("Digital Benefits Deck (for digital welfare services)"), "dbd"}
    ]
  end

  def companion_edition?(edition), do: normalize_edition(edition) in @companion_editions

  def resolve_edition(nil), do: {:ok, @default_edition}

  def resolve_edition(edition) when is_binary(edition) do
    case String.trim(edition) do
      "" -> {:ok, @default_edition}
      trimmed when trimmed in @supported_editions -> {:ok, trimmed}
      _unsupported -> {:error, :unsupported_edition}
    end
  end

  def resolve_edition(_edition), do: {:error, :invalid_edition}

  def normalize_edition(edition) when is_binary(edition) do
    case String.trim(edition) do
      "" -> @default_edition
      trimmed when trimmed in @supported_editions -> trimmed
      _unsupported -> @default_edition
    end
  end

  def normalize_edition(_), do: @default_edition

  def resolve_source_edition(suits_edition, fallback_edition) do
    case resolve_edition_without_default(suits_edition) do
      {:ok, edition} -> edition
      :error -> normalize_edition(fallback_edition)
    end
  end

  defp resolve_edition_without_default(edition) when is_binary(edition) do
    trimmed = String.trim(edition)
    if trimmed in @supported_editions, do: {:ok, trimmed}, else: :error
  end

  defp resolve_edition_without_default(_), do: :error

  def language_options(edition) do
    for language <- available_languages(edition) do
      {Map.get(@language_names, language, language), language}
    end
  end

  def language_or_default(edition, language) do
    if language in available_languages(edition), do: language, else: @default_language
  end

  defp available_languages(edition) do
    edition = normalize_edition(edition)
    Copi.Cornucopia.available_languages(edition, CopiWeb.GameLive.Show.latest_version(edition))
  end

  @doc """
  Loads the decks a form submission needs and returns the submitted suits.
  Suit names differ between languages, so changing the language selects the whole deck again.
  """
  def prepare_submission(catalog, params, current_edition, current_language) do
    source_edition = resolve_source_edition(params["suits_edition"], current_edition)
    source_language = language_or_default(source_edition, params["suits_language"] || current_language)
    edition = normalize_edition(params["edition"])
    language = language_or_default(edition, params["language"])

    catalog =
      catalog
      |> ensure_edition_in_catalog(source_edition, source_language)
      |> ensure_edition_in_catalog(edition, language)

    suits =
      if edition == source_edition and language != source_language,
        do: default_suits_from_catalog(catalog, edition) ++ selected_companion_suits(catalog, edition, params["suits"]),
        else: params["suits"]

    %{catalog: catalog, source_edition: source_edition, language: language, suits: suits}
  end

  defp selected_companion_suits(catalog, edition, suits) do
    for {key, _label} <- companion_options_from_catalog(catalog, edition), key in List.wrap(suits), do: key
  end

  def new_suit_catalog, do: %{decks: %{}, languages: %{}, companion: nil}

  def ensure_edition_in_catalog(catalog, edition, language \\ @default_language) do
    edition = normalize_edition(edition)

    catalog =
      if catalog.languages[edition] == language do
        catalog
      else
        catalog
        |> put_in([:decks, edition], format_list_of_suits_for_checkbox(edition, language))
        |> put_in([:languages, edition], language)
      end

    if edition in @companion_editions and is_nil(catalog.companion),
      do: %{catalog | companion: format_companion_suits_for_checkbox(edition)},
      else: catalog
  end

  def deck_options_from_catalog(catalog, edition) do
    Map.fetch!(catalog.decks, normalize_edition(edition))
  end

  def companion_options_from_catalog(catalog, edition) do
    if companion_edition?(edition), do: catalog.companion || [], else: []
  end

  def default_suits_from_catalog(catalog, edition) do
    catalog
    |> deck_options_from_catalog(edition)
    |> Enum.map(fn {key, _label} -> key end)
  end

  def allowed_suits_from_catalog(catalog, edition) do
    default_suits_from_catalog(catalog, edition) ++
      (catalog
       |> companion_options_from_catalog(edition)
       |> Enum.map(fn {key, _label} -> key end))
  end

  def generate_suit_list_formatted_for_checkbox(edition) do
    format_list_of_suits_for_checkbox(edition)
    |> Enum.map(fn {key, _} -> key end)
  end

  def generate_selected_suits_for_new_game(edition) do
    generate_suit_list_formatted_for_checkbox(edition)
  end

  def current_form_edition(assigns) do
    selected_edition(assigns)
  end

  def resolve_checkbox_suits_with_catalog(catalog, edition, _source_edition, nil) do
    default_checkbox_suits_from_catalog(catalog, edition)
  end

  def resolve_checkbox_suits_with_catalog(catalog, edition, source_edition, suits) when is_list(suits) do
    edition = normalize_edition(edition)
    source_edition = normalize_edition(source_edition)

    if Enum.all?(suits, &(&1 == "")) do
      if edition != source_edition do
        default_checkbox_suits_from_catalog(catalog, edition)
      else
        {:error, :no_playable_suits}
      end
    else
      non_blank = Enum.reject(suits, &(&1 == ""))
      allowed = MapSet.new(allowed_suits_from_catalog(catalog, edition))
      source_allowed = MapSet.new(allowed_suits_from_catalog(catalog, source_edition))

      valid_checkbox_suits =
        non_blank
        |> Enum.filter(&(is_binary(&1) and MapSet.member?(allowed, &1)))
        |> Enum.uniq()

      cond do
        edition != source_edition and switched_from_previous_edition?(non_blank, allowed, source_allowed) ->
          with {:ok, defaults} <- default_checkbox_suits_from_catalog(catalog, edition) do
            {:ok, Enum.uniq(defaults ++ valid_checkbox_suits)}
          end

        valid_checkbox_suits != [] ->
          {:ok, valid_checkbox_suits}

        true ->
          {:error, :no_playable_suits}
      end
    end
  end

  def resolve_checkbox_suits_with_catalog(_catalog, _edition, _source_edition, _malformed_suits) do
    {:error, :no_playable_suits}
  end

  def resolve_checkbox_suits(edition, source_edition, raw_suits) do
    new_suit_catalog()
    |> ensure_edition_in_catalog(edition)
    |> ensure_edition_in_catalog(source_edition)
    |> resolve_checkbox_suits_with_catalog(edition, source_edition, raw_suits)
  end

  def resolve_suits_for_save_with_catalog(catalog, edition, source_edition, raw_suits) do
    with {:ok, checkbox_suits} <- resolve_checkbox_suits_with_catalog(catalog, edition, source_edition, raw_suits) do
      {:ok, checkbox_suits, Enum.uniq(format_suits_before_saving_game(checkbox_suits))}
    end
  end

  def resolve_suits_for_save(edition, raw_suits) do
    resolve_suits_for_save(edition, edition, raw_suits)
  end

  def resolve_suits_for_save(edition, source_edition, raw_suits) do
    new_suit_catalog()
    |> ensure_edition_in_catalog(edition)
    |> ensure_edition_in_catalog(source_edition)
    |> resolve_suits_for_save_with_catalog(edition, source_edition, raw_suits)
  end

  def format_suits_before_saving_game(edition, suits) do
    case resolve_suits_for_save(edition, edition, suits) do
      {:ok, _checkbox_suits, persisted_suits} -> persisted_suits
      {:error, :no_playable_suits} -> []
    end
  end

  defp default_checkbox_suits_from_catalog(catalog, edition) do
    suits = default_suits_from_catalog(catalog, edition)
    if suits == [], do: {:error, :no_playable_suits}, else: {:ok, suits}
  end

  defp switched_from_previous_edition?(non_blank, allowed, source_allowed) do
    Enum.all?(non_blank, &(is_binary(&1) and MapSet.member?(source_allowed, &1))) and
      Enum.any?(non_blank, &(not MapSet.member?(allowed, &1)))
  end

  def format_suits_before_saving_game(suits) do
    regex = ~r/\A\w+-/

    suits
    |> List.wrap()
    |> Enum.filter(&is_binary/1)
    |> Enum.map(fn suit -> String.replace(suit, regex, "") end)
    |> Enum.reject(&(&1 == ""))
  end

  def format_list_of_suits_for_checkbox(selected_edition, language \\ @default_language) do
    Copi.Cornucopia.get_suits_from_selected_deck(selected_edition, language)
    |> Enum.sort()
    |> Enum.map(fn suit -> {"#{selected_edition}-#{suit}", String.capitalize(suit)} end)
  end

  def format_companion_suits_for_checkbox(edition) when edition in @companion_editions do
    Copi.Cornucopia.get_companion_suits()
    |> Enum.map(fn suit -> {"#{@companion_prefix}-#{suit}", suit} end)
  end

  def format_companion_suits_for_checkbox(_edition), do: []

  def get_suits_from_selected_deck(assigns) do
    assigns
    |> selected_edition()
    |> format_list_of_suits_for_checkbox()
  end

  def get_companion_suits_from_selected_deck(assigns) do
    assigns
    |> selected_edition()
    |> format_companion_suits_for_checkbox()
  end

  def show_companion_suits?(assigns) do
    selected_edition(assigns) in @companion_editions
  end

  defp selected_edition(assigns) do
    case assigns[:form] do
      %{source: %Ecto.Changeset{} = changeset} ->
        changeset
        |> Ecto.Changeset.get_field(:edition)
        |> normalize_edition()

      %{source: %{changes: changes}} when is_map(changes) ->
        changes
        |> Map.get(:edition)
        |> normalize_edition()

      _ ->
        @default_edition
    end
  end
end
