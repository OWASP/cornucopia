defmodule Copi.Cornucopia.TranslatedDecksTest do
  use Copi.DataCase, async: true

  alias Copi.Cornucopia.Card

  @decks Path.join(:code.priv_dir(:copi), "repo/cornucopia")

  defp cards(file) do
    %{"suits" => suits} = YamlElixir.read_from_file!(Path.join(@decks, file))

    for suit <- suits, card <- suit["cards"], into: MapSet.new() do
      {suit["id"], card["id"], to_string(card["value"])}
    end
  end

  test "translated decks have the same suits, card ids and values as the English deck" do
    translations = @decks |> File.ls!() |> Enum.filter(&(&1 =~ "-cards-" and not (&1 =~ "-en.yaml")))
    assert "webapp-cards-3.0-hi.yaml" in translations
    assert "mobileapp-cards-2.0-hi.yaml" in translations

    for file <- translations do
      english = String.replace(file, ~r/-[^-]+\.yaml$/, "-en.yaml")
      assert MapSet.symmetric_difference(cards(file), cards(english)) == MapSet.new(), "#{file} does not match #{english}"
    end
  end

  test "translated cards get the same CSS class as the English card" do
    for card <- Repo.all(from c in Card, where: fragment("lower(?)", c.language) != "en") do
      english =
        Repo.one!(
          from c in Card,
            where:
              c.external_id == ^card.external_id and c.edition == ^card.edition and c.version == ^card.version and
                fragment("lower(?)", c.language) == "en"
        )

      assert Card.suit_class(card) == Slug.slugify(english.category)
    end
  end

  test "English cards keep the CSS class of their suit name" do
    for card <- Repo.all(from c in Card, where: fragment("lower(?)", c.language) == "en") do
      assert Card.suit_class(card) == Slug.slugify(card.category)
    end
  end

  test "companion cards link to their own page in the deck file" do
    %{"suits" => suits} = YamlElixir.read_from_file!(Path.join(@decks, "companion-cards-1.0-en.yaml"))

    for suit <- suits, card <- suit["cards"] do
      assert card["url"] == "https://cornucopia.owasp.org/cards/#{card["id"]}"
    end
  end

  test "the LLM card urls migration corrects cards that are already saved with swapped urls" do
    migration = Copi.Repo.Migrations.FixCompanionLlmCardUrls

    unless Code.ensure_loaded?(migration) do
      Code.require_file(Application.app_dir(:copi, "priv/repo/migrations/20270101120000_fix_companion_llm_card_urls.exs"))
    end

    url = fn id -> Repo.get_by!(Card, edition: "companion", external_id: id).url end

    for {id, wrong_id} <- [{"LLM8", "LLM9"}, {"LLM9", "LLM8"}] do
      Repo.get_by!(Card, edition: "companion", external_id: id)
      |> Ecto.Changeset.change(url: "https://cornucopia.owasp.org/cards/#{wrong_id}")
      |> Repo.update!()
    end

    other_url = url.("LLM7")
    migration.up()

    assert url.("LLM8") == "https://cornucopia.owasp.org/cards/LLM8"
    assert url.("LLM9") == "https://cornucopia.owasp.org/cards/LLM9"
    assert url.("LLM7") == other_url
  end

  test "CardMigration converts numeric YAML meta.version values to strings" do
    path = Path.join(System.tmp_dir!(), "numeric-version-deck-#{System.unique_integer([:positive])}.yaml")

    yaml = """
    meta:
      edition: mobileapp
      component: cards
      language: hi
      version: 9.0
    suits:
      - id: "PC"
        name: "प्लेटफ़ॉर्म और कोड"
        cards:
          - id: "PC2"
            value: 2
            desc: "नमूना विवरण"
    """

    File.write!(path, yaml)
    on_exit(fn -> File.rm(path) end)

    Copi.CardMigration.add_cards_to_database(path, nil)

    inserted = Repo.get_by!(Card, edition: "mobileapp", version: "9.0", language: "hi", external_id: "PC2")
    assert inserted.suit_id == "PC"
    assert inserted.value == "2"
  end
end
