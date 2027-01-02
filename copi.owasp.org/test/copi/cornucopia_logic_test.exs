defmodule Copi.CornucopiaLogicTest do
  use Copi.DataCase

  alias Copi.Cornucopia
  alias Copi.Cornucopia.DealtCard
  alias Copi.Repo

  setup do
    {:ok, game} = Cornucopia.create_game(%{name: "Logic Game"})
    {:ok, player1} = Cornucopia.create_player(%{name: "P1", game_id: game.id})
    {:ok, player2} = Cornucopia.create_player(%{name: "P2", game_id: game.id})
    %{game: game, p1: player1, p2: player2}
  end

  defp create_card(category, value, attrs \\ %{}) do
    %{
      category: category, value: value,
      description: "d", misc: "m", edition: "webapp", external_id: "#{category}#{value}",
      language: "en", version: "1",
      owasp_scp: [], owasp_devguide: [], owasp_asvs: [], owasp_appsensor: [],
      capec: [], safecode: [], owasp_mastg: [], owasp_masvs: []
    }
    |> Map.merge(attrs)
    |> Cornucopia.create_card()
  end

  defp play_card(player, card, round) do
    {:ok, dealt} = Repo.insert(%DealtCard{player_id: player.id, card_id: card.id})
    {:ok, _} = Repo.update(Ecto.Changeset.change(dealt, played_in_round: round, updated_at: NaiveDateTime.utc_now() |> NaiveDateTime.truncate(:second)))
    # Sleep to ensure ordering by updated_at works if logic depends on it (it does for lead suit)
    :timer.sleep(10) 
    dealt
  end

  test "highest_scoring_card_in_round simple case", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("Cornucopia", "10") # Trump
    {:ok, c2} = create_card("Authentication", "5")
    
    # Reload game to get players
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    # Both play in round 1
    # P1 leads with Authentication (if played first)
    # Wait, lead suit is determined by FIRST card played.
    d1 = play_card(p1, c2, 1) # Lead suit = Authentication
    d2 = play_card(p2, c1, 1) # Trump (Cornucopia)

    # Need votes?
    # scoring_cards filters cards with > (players-1)/2 votes.
    # players=2. (2-1)/2 = 0.5. So >0 votes.
    # So cards need at least 1 vote to score?
    
    # Let's check logic:
    # def scoring_cards(cards, number_of_players) do
    #   Enum.filter(cards, fn card -> card.played_in_round != nil && Enum.count(card.votes) > (number_of_players - 1) / 2 end)
    # end
    
    # Yes, we need votes.
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d2.id, player_id: p2.id})
    
    # Reload game structure
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])
    
    winner = Cornucopia.highest_scoring_card_in_round(game, 1)
    
    # Cornucopia (Trump) should win over Authentication
    assert winner.id == d2.id
  end

  test "ordered_cards_played_in_round returns cards in order", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("A", "1")
    {:ok, c2} = create_card("B", "2")
    
    d1 = play_card(p1, c1, 1)
    # Manually update updated_at to be distinct (seconds)
    {:ok, d1} = Repo.update(Ecto.Changeset.change(d1, updated_at: NaiveDateTime.utc_now() |> NaiveDateTime.add(-10, :second) |> NaiveDateTime.truncate(:second)))
    
    d2 = play_card(p2, c2, 1)
    
    # Reload game to preload assoc
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: :card])
    
    cards = Cornucopia.ordered_cards_played_in_round(game, 1)
    assert Enum.count(cards) == 2
    assert List.first(cards).id == d1.id
    assert List.last(cards).id == d2.id
  end

  test "lead suit follows the first card played when a round spans two months", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("Authentication", "3")
    {:ok, c2} = create_card("Cryptography", "K")

    d1 = play_card(p1, c1, 1)
    d2 = play_card(p2, c2, 1)

    for {dealt, played_at} <- [{d1, ~N[2026-01-31 23:59:00]}, {d2, ~N[2026-02-01 00:01:00]}] do
      Repo.update_all(from(dc in DealtCard, where: dc.id == ^dealt.id), set: [updated_at: played_at])
      Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: dealt.id, player_id: p1.id})
    end

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    assert Enum.map(Cornucopia.ordered_cards_played_in_round(game, 1), & &1.id) == [d1.id, d2.id]
    assert Cornucopia.highest_scoring_card_in_round(game, 1).id == d1.id
  end

  test "list_cards_shuffled returns cards" do
    create_card("S", "10")
    # list_cards_shuffled(edition, suits, version)
    cards = Cornucopia.list_cards_shuffled("webapp", ["S"], "1")
    assert Enum.count(cards) > 0
  end

  test "list_cards_shuffled includes companion cards for web and mobile games" do
    create_card("Authentication", "2")
    create_card("Large Language Models", "2", %{
      edition: "companion",
      external_id: "TESTLLM2",
      version: "1.0"
    })

    cards = Cornucopia.list_cards_shuffled("webapp", ["Authentication", "Large Language Models"], "1")

    assert Enum.any?(cards, &(&1.edition == "webapp"))
    assert Enum.any?(cards, &(&1.edition == "companion"))
  end

  test "list_cards_shuffled ignores companion cards for non-host games" do
    create_card("Large Language Models", "2", %{
      edition: "companion",
      external_id: "TESTLLM2EOP",
      version: "1.0"
    })

    cards = Cornucopia.list_cards_shuffled("eop", ["Large Language Models"], "1")

    assert cards == []
  end

  test "get_suits_from_selected_deck filters Wild Card suits", %{game: _game} do
    create_card("Wild Card", "1")
    create_card("Hearts", "5")
    create_card("WILD CARD", "2")

    suits = Cornucopia.get_suits_from_selected_deck("webapp")
    
    refute "Wild Card" in suits
    refute "WILD CARD" in suits
  end

  test "unplayed_cards filters correctly", %{game: _game, p1: p1} do
    {:ok, c1} = create_card("S", "1")
    {:ok, c2} = create_card("S", "2")
    
    {:ok, d1} = Repo.insert(%DealtCard{player_id: p1.id, card_id: c1.id})
    _d2 = play_card(p1, c2, 1)
    
    # Reload both cards from database to get updated played_in_round value
    d1_reloaded = Repo.get!(DealtCard, d1.id)
    cards = Repo.all(from d in DealtCard, where: d.player_id == ^p1.id)
    
    unplayed = Cornucopia.unplayed_cards(cards)
    
    assert Enum.count(unplayed) == 1
    assert List.first(unplayed).id == d1_reloaded.id
  end

  test "played_cards filters correctly", %{game: _game, p1: p1} do
    {:ok, c1} = create_card("S", "1")
    {:ok, c2} = create_card("S", "2")
    
    {:ok, _d1} = Repo.insert(%DealtCard{player_id: p1.id, card_id: c1.id})
    d2 = play_card(p1, c2, 1)
    
    # Reload all cards from database to get updated played_in_round values
    cards = Repo.all(from d in DealtCard, where: d.player_id == ^p1.id)
    played = Cornucopia.played_cards(cards)
    
    assert Enum.count(played) == 1
    assert List.first(played).id == d2.id
  end

  test "scoring_cards requires votes", %{game: _game, p1: p1} do
    {:ok, c1} = create_card("S", "1")
    {:ok, c2} = create_card("S", "2")
    
    d1 = play_card(p1, c1, 1)
    d2 = play_card(p1, c2, 1)
    
    # Add vote to d1 only
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    
    # Reload to get votes
    d1 = Repo.get!(DealtCard, d1.id) |> Repo.preload(:votes)
    d2 = Repo.get!(DealtCard, d2.id) |> Repo.preload(:votes)
    
    scoring = Cornucopia.scoring_cards([d1, d2], 2)
    
    assert Enum.count(scoring) == 1
    assert List.first(scoring).id == d1.id
  end

  test "highest_scoring_cards_for_player filters by player", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("A", "10")
    {:ok, c2} = create_card("A", "5")
    
    d1 = play_card(p1, c1, 1)
    d2 = play_card(p2, c2, 1)
    
    # Add votes
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d2.id, player_id: p2.id})
    
    # Reload game
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])
    
    p1_highest = Cornucopia.highest_scoring_cards_for_player(p1, game)
    
    # P1's 10 should be the highest
    assert Enum.count(p1_highest) == 1
    assert List.first(p1_highest).id == d1.id
  end

  test "all_dealt_cards aggregates all cards", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("A", "1")
    {:ok, c2} = create_card("B", "2")
    {:ok, c3} = create_card("C", "3")
    
    {:ok, d1} = Repo.insert(%DealtCard{player_id: p1.id, card_id: c1.id})
    {:ok, d2} = Repo.insert(%DealtCard{player_id: p1.id, card_id: c2.id})
    {:ok, d3} = Repo.insert(%DealtCard{player_id: p2.id, card_id: c3.id})
    
    # Reload game with preloads
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: :card])
    
    all_cards = Cornucopia.all_dealt_cards(game)
    all_card_ids = Enum.map(all_cards, & &1.id)
    
    assert Enum.count(all_cards) == 3
    assert d1.id in all_card_ids
    assert d2.id in all_card_ids
    assert d3.id in all_card_ids
  end

  test "lead-suit wins when no jokers or trumps present", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("Authentication", "K")
    {:ok, c2} = create_card("Authentication", "5")

    d1 = play_card(p1, c1, 1)  # leads with Authentication K
    d2 = play_card(p2, c2, 1)  # follows with Authentication 5

    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d2.id, player_id: p2.id})

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])
    winner = Cornucopia.highest_scoring_card_in_round(game, 1)
    # "K" is higher than "5" in card_order; both Authentication (lead suit, no jokers/trumps)
    assert winner.id == d1.id
  end

  test "jokers trump all other cards", %{game: game, p1: p1, p2: p2} do
    {:ok, joker} = create_card("Joker", "JokerA")
    {:ok, trump} = create_card("Cornucopia", "A")

    d1 = play_card(p1, trump, 1)
    d2 = play_card(p2, joker, 1)

    # Add votes
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d2.id, player_id: p2.id})

    # Reload game
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    winner = Cornucopia.highest_scoring_card_in_round(game, 1)

    # Joker should win
    assert winner.id == d2.id
  end

  test "highest_scoring_card_in_round returns nil when no cards have enough votes",
       %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("Authentication", "3")
    {:ok, c2} = create_card("Authentication", "7")

    # Play cards but add NO votes → scoring_cards filters all out → special_lead_cards([]) → nil path
    play_card(p1, c1, 1)
    play_card(p2, c2, 1)

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    result = Cornucopia.highest_scoring_card_in_round(game, 1)
    assert result == nil
  end

  test "lead suit wins when no trump or joker present", %{game: game, p1: p1, p2: p2} do
    {:ok, c1} = create_card("Authentication", "3")
    {:ok, c2} = create_card("Authentication", "8")

    # p1 plays first (leads with Authentication), p2 follows
    d1 = play_card(p1, c1, 1)
    :timer.sleep(15)
    d2 = play_card(p2, c2, 1)

    # Add votes to both (2 players, need > 0.5 votes each)
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d1.id, player_id: p1.id})
    Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: d2.id, player_id: p2.id})

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    winner = Cornucopia.highest_scoring_card_in_round(game, 1)

    # "8" ranks higher than "3" in card_order → d2 wins
    assert winner.id == d2.id
  end

  test "highest_scoring_card_in_round returns nil when no cards played in game",
       %{game: game} do
    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])
    assert Cornucopia.highest_scoring_card_in_round(game, 1) == nil
  end

  test "highest_scoring_card_in_round evaluates each round independently",
       %{game: game, p1: p1, p2: p2} do
    {:ok, r1_c1} = create_card("Authentication", "K")
    {:ok, r1_c2} = create_card("Authentication", "5")
    {:ok, r2_c1} = create_card("Cryptography", "Q")
    {:ok, r2_c2} = create_card("Cryptography", "3")
    {:ok, r3_trump} = create_card("Cornucopia", "10")
    {:ok, r3_lead} = create_card("Data Validation & Encoding", "A")
    {:ok, r4_joker} = create_card("Joker", "JokerA")
    {:ok, r4_trump} = create_card("Cornucopia", "A")

    d1 = play_card(p1, r1_c1, 1)
    d2 = play_card(p2, r1_c2, 1)
    d3 = play_card(p2, r2_c1, 2)
    d4 = play_card(p1, r2_c2, 2)
    d5 = play_card(p1, r3_lead, 3)
    d6 = play_card(p2, r3_trump, 3)
    d7 = play_card(p1, r4_joker, 4)
    d8 = play_card(p2, r4_trump, 4)

    for {card, voter} <- [{d1, p2}, {d2, p1}, {d3, p1}, {d4, p2}, {d5, p2}, {d6, p1}, {d7, p2}, {d8, p1}] do
      Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: card.id, player_id: voter.id})
    end

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    assert Cornucopia.highest_scoring_card_in_round(game, 1).id == d1.id
    assert Cornucopia.highest_scoring_card_in_round(game, 2).id == d3.id
    assert Cornucopia.highest_scoring_card_in_round(game, 3).id == d6.id
    assert Cornucopia.highest_scoring_card_in_round(game, 4).id == d7.id
    assert Enum.map(Cornucopia.highest_scoring_cards_for_player(p1, game), & &1.id) |> Enum.sort() ==
             Enum.sort([d1.id, d7.id])
    assert Enum.map(Cornucopia.highest_scoring_cards_for_player(p2, game), & &1.id) |> Enum.sort() ==
             Enum.sort([d3.id, d6.id])
  end

  test "cumulus access & secrets trump suit beats non-trump lead suit and selects highest trump",
       %{game: game, p1: p1, p2: p2} do
    {:ok, p3} = Cornucopia.create_player(%{name: "P3", game_id: game.id})
    {:ok, delivery_ace} = create_card("delivery", "A", %{edition: "cumulus", version: "1.1"})
    {:ok, access_low} = create_card("access & secrets", "2", %{edition: "cumulus", version: "1.1"})
    {:ok, access_high} = create_card("access & secrets", "K", %{edition: "cumulus", version: "1.1"})

    d1 = play_card(p1, delivery_ace, 1)
    d2 = play_card(p2, access_low, 1)
    d3 = play_card(p3, access_high, 1)

    base_time = NaiveDateTime.utc_now() |> NaiveDateTime.truncate(:second)

    for {dealt, offset} <- [{d1, -20}, {d2, -10}, {d3, -5}] do
      ts = NaiveDateTime.add(base_time, offset, :second)
      Repo.update_all(from(dc in DealtCard, where: dc.id == ^dealt.id), set: [updated_at: ts])
    end

    for card <- [d1, d2, d3], voter <- [p1, p2] do
      Repo.insert!(%Copi.Cornucopia.Vote{dealt_card_id: card.id, player_id: voter.id})
    end

    game = Cornucopia.get_game!(game.id) |> Repo.preload(players: [dealt_cards: [:card, :votes]])

    assert Enum.map(Cornucopia.ordered_cards_played_in_round(game, 1), & &1.id) == [d1.id, d2.id, d3.id]
    assert Cornucopia.highest_scoring_card_in_round(game, 1).id == d3.id
    assert Enum.map(Cornucopia.highest_scoring_cards_for_player(p3, game), & &1.id) == [d3.id]
    assert Cornucopia.highest_scoring_cards_for_player(p1, game) == []
  end
end
