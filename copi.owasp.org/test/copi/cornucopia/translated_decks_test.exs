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
end
