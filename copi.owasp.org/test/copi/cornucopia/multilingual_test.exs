defmodule Copi.Cornucopia.MultilingualTest do
  use Copi.DataCase, async: false

  alias Copi.Cornucopia
  alias Copi.Cornucopia.{Card, DealtCard, Vote}

  @trump_suit_names ["CORNUCOPIA", "DATASET RISK", "ELEVATION OF PRIVILEGE", "ACCESS & SECRETS"]

  setup do
    previous = Application.get_env(:copi, :multilingual_enabled)
    on_exit(fn -> Application.put_env(:copi, :multilingual_enabled, previous) end)
    Application.put_env(:copi, :multilingual_enabled, false)
  end

  defp create_card(attrs) do
    {:ok, card} =
      %{
        category: "AUTHENTICATION", suit_id: "AT", value: "2", description: "d", misc: "m",
        edition: "webapp", external_id: "TEST2", language: "en", version: "test",
        owasp_scp: [], owasp_devguide: [], owasp_asvs: [], owasp_appsensor: [],
        capec: [], safecode: [], owasp_mastg: [], owasp_masvs: []
      }
      |> Map.merge(attrs)
      |> Cornucopia.create_card()

    card
  end

  defp english_cards, do: from(c in Card, where: fragment("lower(?)", c.language) == "en")

  defp winner(cards) do
    {:ok, game} = Cornucopia.create_game(%{name: "Multilingual"})
    start = NaiveDateTime.utc_now() |> NaiveDateTime.truncate(:second)

    players =
      for i <- 1..length(cards) do
        {:ok, player} = Cornucopia.create_player(%{name: "P#{i}", game_id: game.id})
        player
      end

    for {{card, player}, i} <- cards |> Enum.zip(players) |> Enum.with_index() do
      dealt =
        Repo.insert!(%DealtCard{
          player_id: player.id,
          card_id: card.id,
          played_in_round: 1,
          updated_at: NaiveDateTime.add(start, i, :second)
        })

      for voter <- players, do: Repo.insert!(%Vote{dealt_card_id: dealt.id, player_id: voter.id})
    end

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])
    Cornucopia.highest_scoring_card_in_round(game, 1).card
  end

  describe "scoring by suit id" do
    test "a translated trump card beats the lead suit" do
      lead = create_card(%{category: "प्रमाणीकरण", value: "A", language: "hi", external_id: "ATA"})
      trump = create_card(%{category: "कॉर्नुकोपिया", suit_id: "C", language: "hi", external_id: "C2"})

      assert winner([lead, trump]).id == trump.id
    end

    test "a higher card outside the lead suit does not win" do
      lead = create_card(%{category: "प्रमाणीकरण", value: "3", language: "hi", external_id: "AT3"})
      other = create_card(%{category: "सत्र प्रबंधन", suit_id: "SM", value: "K", language: "hi", external_id: "SMK"})

      assert winner([lead, other]).id == lead.id
    end

    test "cards without a suit id are scored by their English suit name" do
      lead = create_card(%{suit_id: nil, value: "A", external_id: "ATA"})
      trump = create_card(%{category: "Cornucopia", suit_id: nil, external_id: "C2"})

      assert winner([lead, trump]).id == trump.id
    end
  end

  test "a higher card follows suit when only one of the cards has a suit id" do
    lead = create_card(%{suit_id: nil, value: "3", external_id: "AT3"})
    higher = create_card(%{value: "K", external_id: "ATK"})

    assert winner([lead, higher]).id == higher.id
  end

  describe "suit ids in the database" do
    test "every card from the decks has one" do
      assert Repo.aggregate(Card, :count) > 0
      assert Repo.all(from c in Card, where: is_nil(c.suit_id)) == []
    end

    test "each suit name in a deck has its own suit id" do
      suits =
        Repo.all(from c in english_cards(), distinct: true, select: {c.edition, c.version, c.category, c.suit_id})

      assert suits == Enum.uniq_by(suits, fn {edition, version, category, _} -> {edition, version, category} end)
      assert suits == Enum.uniq_by(suits, fn {edition, version, _, suit_id} -> {edition, version, suit_id} end)
    end

    test "the same suits are trump as before" do
      suits = Repo.all(from c in english_cards(), distinct: true, select: {c.category, c.suit_id})

      for {{category, suit_id}, i} <- Enum.with_index(suits) do
        lead = create_card(%{category: "Lead", suit_id: "LEAD", value: "A", external_id: "LEAD#{i}"})
        card = create_card(%{category: category, suit_id: suit_id, external_id: "OTHER#{i}"})

        expected = if String.upcase(category) in @trump_suit_names, do: card.id, else: lead.id
        assert winner([lead, card]).id == expected, "wrong winner for #{category}"
      end
    end
  end

  describe "with multilingual decks" do
    setup do
      %{
        english: create_card(%{}),
        hindi: create_card(%{category: "प्रमाणीकरण", language: "hi"})
      }
    end

    test "disabled, only English cards are used", %{english: english, hindi: hindi} do
      suits = [english.category, hindi.category]

      assert Enum.map(Cornucopia.list_cards_shuffled("webapp", suits, "test", "hi"), & &1.id) == [english.id]
      assert Cornucopia.get_card_by_external_id!("test", "TEST2", "hi").id == english.id
      refute hindi.category in Cornucopia.get_suits_from_selected_deck("webapp", "hi")
      refute hindi.id in Enum.map(Cornucopia.list_cards(), & &1.id)
    end

    test "enabled, English is still the default", %{english: english, hindi: hindi} do
      Application.put_env(:copi, :multilingual_enabled, true)
      suits = [english.category, hindi.category]

      assert Enum.map(Cornucopia.list_cards_shuffled("webapp", suits, "test"), & &1.id) == [english.id]
      assert Cornucopia.get_card_by_external_id!("test", "TEST2").id == english.id
      refute hindi.category in Cornucopia.get_suits_from_selected_deck("webapp")
    end

    test "enabled, translated wild cards are not a playable suit" do
      Application.put_env(:copi, :multilingual_enabled, true)
      wild_card = create_card(%{category: "वाइल्ड कार्ड", suit_id: "WC", value: "JokerA", language: "hi", external_id: "JOA"})

      refute wild_card.category in Cornucopia.get_suits_from_selected_deck("webapp", "hi")
    end

    test "enabled, the requested language is used", %{english: english, hindi: hindi} do
      Application.put_env(:copi, :multilingual_enabled, true)
      suits = [english.category, hindi.category]

      assert Enum.map(Cornucopia.list_cards_shuffled("webapp", suits, "test", "hi"), & &1.id) == [hindi.id]
      assert Cornucopia.get_card_by_external_id!("test", "TEST2", "hi").id == hindi.id
      assert hindi.id in Enum.map(Cornucopia.list_cards("hi"), & &1.id)
      refute english.id in Enum.map(Cornucopia.list_cards("hi"), & &1.id)

      hindi_suits = Cornucopia.get_suits_from_selected_deck("webapp", "hi")
      assert hindi.category in hindi_suits
      refute english.category in hindi_suits
    end

    test "enabled, list_cards/1 and get_card_by_external_id!/3 fall back to English when a deck is untranslated" do
      Application.put_env(:copi, :multilingual_enabled, true)

      untranslated =
        create_card(%{
          edition: "eop",
          category: "Spoofing",
          suit_id: "SP",
          external_id: "FALLBACK2",
          version: "5.10",
          language: "en"
        })

      older_hindi =
        create_card(%{
          edition: "eop",
          category: "स्पूफ़िंग",
          suit_id: "SP",
          external_id: "FALLBACK2",
          version: "5.2",
          language: "hi"
        })

      listed_ids = Enum.map(Cornucopia.list_cards("hi"), & &1.id)
      assert untranslated.id in listed_ids
      refute older_hindi.id in listed_ids

      assert Cornucopia.get_card_by_external_id!("5.10", "FALLBACK2", "hi").id == untranslated.id

      assert_raise Ecto.NoResultsError, fn ->
        Cornucopia.get_card_by_external_id!("5.10", "MISSING_CARD", "hi")
      end
    end
  end

  test "every edition can still be dealt" do
    for edition <- ~w(webapp mobileapp mlsec cumulus eop dbd) do
      suits = Cornucopia.get_suits_from_selected_deck(edition)
      version = CopiWeb.GameLive.Show.latest_version(edition)

      in_database =
        Repo.aggregate(from(c in english_cards(), where: c.edition == ^edition and c.version == ^version and c.category in ^suits), :count)

      assert in_database > 0
      assert length(Cornucopia.list_cards_shuffled(edition, suits, version)) == in_database
    end

    assert length(Cornucopia.get_companion_suits()) == 6
  end
end
