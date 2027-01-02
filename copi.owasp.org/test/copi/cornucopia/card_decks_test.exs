defmodule Copi.Cornucopia.CardDecksTest do
  use Copi.DataCase, async: true

  alias Copi.Cornucopia.Card

  @decks Path.join(:code.priv_dir(:copi), "repo/cornucopia")

  test "every card in the deck files is saved in the database" do
    files = @decks |> File.ls!() |> Enum.filter(&(&1 =~ "-cards-"))
    assert "dbd-cards-1.0-en.yaml" in files

    for file <- files do
      %{"meta" => meta, "suits" => suits} = YamlElixir.read_from_file!(Path.join(@decks, file))
      ids = for suit <- suits, card <- suit["cards"], do: card["id"]

      saved =
        Repo.all(
          from c in Card,
            where: c.edition == ^meta["edition"] and c.version == ^to_string(meta["version"]) and c.language == ^meta["language"],
            select: c.external_id
        )

      assert ids -- saved == [], "#{file} has cards that are not in the database"
    end
  end

  test "the missing Joker migration adds JOB to a database that only has JOA" do
    migration = Copi.Repo.Migrations.AddMissingDbdJoker

    unless Code.ensure_loaded?(migration) do
      Code.require_file(Application.app_dir(:copi, "priv/repo/migrations/20270101130000_add_missing_dbd_joker.exs"))
    end

    dbd_cards = fn -> Repo.all(from c in Card, where: c.edition == "dbd", order_by: c.id) end

    Repo.delete!(Repo.get_by!(Card, edition: "dbd", external_id: "JOB"))
    before = dbd_cards.()
    assert Enum.any?(before, &(&1.external_id == "JOA"))

    migration.up()

    assert [%Card{external_id: "JOB", value: "Joker"}] = dbd_cards.() -- before
    assert before -- dbd_cards.() == []
  end
end
