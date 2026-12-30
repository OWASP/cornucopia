defmodule Copi.Cornucopia do
  @moduledoc """
  The Cornucopia context.
  """

  import Ecto.Query, warn: false
  alias Copi.Repo

  alias Copi.Cornucopia.Game
  alias Copi.Cornucopia.Card
  alias Copi.Cornucopia.Player

  @companion_edition "companion"
  @companion_version "1.0"
  @companion_host_editions ["webapp", "mobileapp"]
  @trump_categories ["CORNUCOPIA", "DATASET RISK", "ELEVATION OF PRIVILEGE", "ACCESS & SECRETS"]
  @trump_suit_ids ["C", "CM", "COR", "EDR", "EP", "AS"]
  @default_language "en"

  @doc """
  Returns the list of games.

  ## Examples

      iex> list_games()
      [%Game{}, ...]

  """
  def list_games do
    Repo.all(Game)
  end

  @doc """
  Gets a single game.

  Raises `Ecto.NoResultsError` if the Game does not exist.

  ## Examples

      iex> get_game!(123)
      %Game{}

      iex> get_game!(456)
      ** (Ecto.NoResultsError)

  """
  def get_game!(id), do: Repo.get!(Game, id)

  @doc """
  Creates a game.

  ## Examples

      iex> create_game(%{field: value})
      {:ok, %Game{}}

      iex> create_game(%{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def create_game(attrs \\ %{}) do
    # Not a schema default: those are evaluated once, when the module is compiled.
    %Game{created_at: DateTime.truncate(DateTime.utc_now(), :second)}
    |> Game.changeset(attrs)
    |> Repo.insert()
  end

  @doc """
  Updates a game.

  ## Examples

      iex> update_game(game, %{field: new_value})
      {:ok, %Game{}}

      iex> update_game(game, %{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def update_game(%Game{} = game, attrs) do
    game
    |> Game.changeset(attrs)
    |> Repo.update()
  end

  @doc """
  Deletes a game.

  ## Examples

      iex> delete_game(game)
      {:ok, %Game{}}

      iex> delete_game(game)
      {:error, %Ecto.Changeset{}}

  """
  def delete_game(%Game{} = game) do
    Repo.delete(game)
  end

  @doc """
  Returns an `%Ecto.Changeset{}` for tracking game changes.

  ## Examples

      iex> change_game(game)
      %Ecto.Changeset{data: %Game{}}

  """
  def change_game(%Game{} = game, attrs \\ %{}) do
    Game.changeset(game, attrs)
  end

  @doc """
  Returns the card language to use. Always English while multilingual decks are disabled.
  """
  def card_language(language) do
    if Application.get_env(:copi, :multilingual_enabled, false) do
      String.downcase(language)
    else
      @default_language
    end
  end

  @doc """
  Returns the languages a deck can be played in, English first.
  """
  def available_languages(edition, version) do
    if Application.get_env(:copi, :multilingual_enabled, false) do
      translations =
        Repo.all(
          from c in Card,
            where: c.edition == ^edition and c.version == ^version and fragment("lower(?)", c.language) != @default_language,
            select: fragment("lower(?)", c.language),
            distinct: true
        )

      [@default_language | Enum.sort(translations)]
    else
      [@default_language]
    end
  end

  # The English decks store the language as either "EN" or "en".
  defp in_language(query, language) do
    where(query, [c], fragment("lower(?)", c.language) == ^language)
  end

  def get_suits_from_selected_deck(selected_edition, language \\ @default_language) do
    database_query = from c in in_language(Card, card_language(language)),
    where: c.edition == ^selected_edition and (is_nil(c.suit_id) or c.suit_id != "WC"),
    select: c.category,
    distinct: true

    Enum.reduce(["Wild Card", "WILD CARD"], Repo.all(database_query), fn item, acc ->
      List.delete(acc, item)
    end)
  end

  def get_companion_suits do
    companion_edition = @companion_edition
    companion_version = @companion_version

    database_query =
      from c in in_language(Card, @default_language),
        where: c.edition == ^companion_edition and c.version == ^companion_version,
        select: c.category,
        distinct: true,
        order_by: [asc: c.category]

    Repo.all(database_query)
  end

  @doc """
  Returns the list of players.

  ## Examples

      iex> list_players()
      [%Player{}, ...]

  """

  def list_players(game_id) do
    Repo.all(from p in Player, where: p.game_id == ^game_id)
  end

  @doc """
  Gets a single player.

  Raises `Ecto.NoResultsError` if the Player does not exist.

  ## Examples

      iex> get_player!(123)
      %Player{}

      iex> get_player!(456)
      ** (Ecto.NoResultsError)

  """
  def get_player!(id), do: Repo.get!(Player, id)

  @doc """
  Gets a single player scoped to the given game.

  Returns `{:ok, %Player{}}` if found within the game, or `{:error, :not_found}`
  if either ID is invalid or the player does not belong to the game.
  """
  def get_player_in_game(game_id, id) do
    with {:ok, cast_game_id} <- Ecto.ULID.cast(game_id),
         {:ok, cast_id} <- Ecto.ULID.cast(id),
         %Player{} = player <- Repo.get_by(Player, id: cast_id, game_id: cast_game_id) do
      {:ok, player}
    else
      _ -> {:error, :not_found}
    end
  end

  @doc """
  Creates a player.

  ## Examples

      iex> create_player(%{field: value})
      {:ok, %Player{}}

      iex> create_player(%{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def create_player(attrs \\ %{}) do
    # V15.4: Use transaction with row locking to prevent TOCTOU race condition
    # when checking if game has started before creating player
    game_id = attrs["game_id"] || attrs[:game_id]

    Repo.transaction(fn ->
      # Lock the game row for update to prevent race conditions
      case game_id && Repo.get(Game, game_id, lock: "FOR UPDATE") do
        nil ->
          # No game_id provided or game not found - let changeset validation handle it
          case %Player{} |> Player.changeset(attrs) |> Repo.insert() do
            {:ok, player} -> player
            {:error, changeset} -> Repo.rollback(changeset)
          end

        %Game{started_at: started_at} when started_at != nil ->
          Repo.rollback(:game_already_started)

        %Game{} ->
          case %Player{} |> Player.changeset(attrs) |> Repo.insert() do
            {:ok, player} -> player
            {:error, changeset} -> Repo.rollback(changeset)
          end
      end
    end)
    |> case do
      {:ok, player} -> {:ok, player}
      {:error, :game_already_started} -> {:error, :game_already_started}
      {:error, %Ecto.Changeset{} = changeset} -> {:error, changeset}
    end
  end

  @doc """
  Updates a player.

  ## Examples

      iex> update_player(player, %{field: new_value})
      {:ok, %Player{}}

      iex> update_player(player, %{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def update_player(%Player{} = player, attrs) do
    player
    |> Player.changeset(attrs)
    |> Repo.update()
  end

  @doc """
  Updates a player's attributes inside a transaction while locking the parent game row.

  Rejects updates if the game does not exist, has already started, or the player
  no longer belongs to that game. Any `game_id` key in `attrs` is ignored.
  """
  def update_player_in_unstarted_game(%Player{} = player, attrs) do
    safe_attrs = Map.drop(attrs, ["game_id", :game_id])

    Repo.transaction(fn ->
      case Repo.get(Game, player.game_id, lock: "FOR UPDATE") do
        nil ->
          Repo.rollback(:game_not_found)

        %Game{started_at: started_at} when started_at != nil ->
          Repo.rollback(:game_already_started)

        %Game{} ->
          case Repo.get_by(Player, id: player.id, game_id: player.game_id) do
            nil ->
              Repo.rollback(:player_not_found)

            current_player ->
              case current_player |> Player.changeset(safe_attrs) |> Repo.update() do
                {:ok, updated_player} -> updated_player
                {:error, changeset} -> Repo.rollback(changeset)
              end
          end
      end
    end)
  end

  @doc """
  Deletes a player.

  ## Examples

      iex> delete_player(player)
      {:ok, %Player{}}

      iex> delete_player(player)
      {:error, %Ecto.Changeset{}}

  """
  def delete_player(%Player{} = player) do
    Repo.delete(player)
  end

  @doc """
  Returns an `%Ecto.Changeset{}` for tracking player changes.

  ## Examples

      iex> change_player(player)
      %Ecto.Changeset{data: %Player{}}

  """
  def change_player(%Player{} = player, attrs \\ %{}) do
    Player.changeset(player, attrs)
  end

  alias Copi.Cornucopia.Card

  @doc """
  Returns the list of cards.

  ## Examples

      iex> list_cards()
      [%Card{}, ...]

  """
  def list_cards do
    # Temporary fix: get all cards and deduplicate in memory
    # This is less efficient but guaranteed to work
    Card
    |> in_language(@default_language)
    |> Repo.all()
    |> Enum.group_by(fn card -> {card.external_id, card.edition, card.language} end)
    |> Enum.map(fn {_key, cards} -> 
         # Get the card with the highest version (simple string comparison)
         Enum.max_by(cards, fn card -> card.version end)
       end)
    |> Enum.sort_by(fn card -> {card.edition, card.external_id, card.language} end)
  end

  def list_cards_shuffled(edition, suits, version, language \\ @default_language)

  def list_cards_shuffled(edition, suits, version, language) when edition in @companion_host_editions do
    companion_edition = @companion_edition
    companion_version = @companion_version
    card_language = card_language(language)

    Card
    |> where(
      [c],
      c.category in ^suits and
        ((c.edition == ^edition and c.version == ^version and
            fragment("lower(?)", c.language) == ^card_language) or
           (c.edition == ^companion_edition and c.version == ^companion_version and
              fragment("lower(?)", c.language) == ^@default_language))
    )
    |> order_by(fragment("RANDOM()"))
    |> Repo.all()
  end

  def list_cards_shuffled(edition, suits, version, language) do
    Card
    |> in_language(card_language(language))
    |> where(
      [c],
      c.category in ^suits and c.edition == ^edition and c.version == ^version
    )
    |> order_by(fragment("RANDOM()"))
    |> Repo.all()
  end

  @doc """
  Gets a single card.

  Raises `Ecto.NoResultsError` if the Card does not exist.

  ## Examples

      iex> get_card!(123)
      %Card{}

      iex> get_card!(456)
      ** (Ecto.NoResultsError)

  """
  def get_card!(id), do: Repo.get!(Card, id)

  @doc """
  Gets a single card from its external id.

  Raises `Ecto.NoResultsError` if the Card does not exist.

  ## Examples

      iex> get_card_by_external_id!("1.0", "DV2")
      %Card{}

      iex> get_card_by_external_id!("1.0", "XXX")
      ** (Ecto.NoResultsError)

  """
  def get_card_by_external_id!(version, external_id, language \\ @default_language) do
    Card
    |> in_language(card_language(language))
    |> Repo.get_by!(version: version, external_id: external_id)
  end

  @doc """
  Creates a card.

  ## Examples

      iex> create_card(%{field: value})
      {:ok, %Card{}}

      iex> create_card(%{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def create_card(attrs \\ %{}) do
    %Card{}
    |> Card.changeset(attrs)
    |> Repo.insert()
  end

  @doc """
  Updates a card.

  ## Examples

      iex> update_card(card, %{field: new_value})
      {:ok, %Card{}}

      iex> update_card(card, %{field: bad_value})
      {:error, %Ecto.Changeset{}}

  """
  def update_card(%Card{} = card, attrs) do
    card
    |> Card.changeset(attrs)
    |> Repo.update()
  end

  @doc """
  Deletes a card.

  ## Examples

      iex> delete_card(card)
      {:ok, %Card{}}

      iex> delete_card(card)
      {:error, %Ecto.Changeset{}}

  """
  def delete_card(%Card{} = card) do
    Repo.delete(card)
  end

  @doc """
  Returns an `%Ecto.Changeset{}` for tracking card changes.

  ## Examples

      iex> change_card(card)
      %Ecto.Changeset{data: %Card{}}

  """
  def change_card(%Card{} = card, attrs \\ %{}) do
    Card.changeset(card, attrs)
  end

  def highest_scoring_cards_in_game(game) do
    Enum.reduce(game.players, [], fn player, cards -> (player.dealt_cards |> played_cards) ++ cards end) # Combine all played cards from all players
      |> lead_suit_cards # Filter to just the lead suit cards
      |> scoring_cards(Enum.count(game.players)) # Filter to just the cards that scored
      |> Enum.group_by(fn card -> card.played_in_round end) # Convert to map where {round, [scoring_cards]}
      |> Enum.flat_map(fn {_, cards} -> cards |> special_lead_cards() |> highest_card() end) # Back to a list of just the highest scoring card in each round
  end

  def highest_scoring_cards_for_player(player, game) do
    highest_scoring_cards_in_game(game)
      |> Enum.filter(fn dealt_card -> dealt_card.player_id == player.id end)
  end

  def highest_scoring_card_in_round(game, round) do
    highest_scoring_cards_in_game(game)
      |> Enum.find(fn dealt_card -> dealt_card.played_in_round == round end)
  end

  defp highest_card(cards) do
    card_order = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A", "JokerB", "JokerA"]

    Enum.group_by(cards, fn dealt_card -> Enum.find_index(card_order, fn value -> value == dealt_card.card.value end) end)
      |> Enum.max_by(fn {index, _cards} -> index end)
      |> elem(1)
  end

  # Cards without a suit id fall back to the English suit name.
  defp trump_card?(%{card: %{suit_id: nil, category: category}}), do: String.upcase(category) in @trump_categories
  defp trump_card?(%{card: %{suit_id: suit_id}}), do: suit_id in @trump_suit_ids

  defp same_suit?(%{card: %{suit_id: a}}, %{card: %{suit_id: b}}) when is_binary(a) and is_binary(b), do: a == b
  defp same_suit?(a, b), do: a.card.category == b.card.category

  defp special_lead_cards(ordered_played_cards) do
    jokers = Enum.filter(ordered_played_cards, fn card ->
      card.card.value in ["JokerA", "JokerB"]
    end)

    if jokers != [] do
      jokers
    else
      trumps = Enum.filter(ordered_played_cards, &trump_card?/1)

      if trumps != [] do
        trumps
      else
        lead_card = List.first(ordered_played_cards)
        Enum.filter(ordered_played_cards, fn card ->
          same_suit?(card, lead_card)
        end)
      end
    end
  end

  def unplayed_cards(cards) do
    Enum.filter(cards, fn card -> card.played_in_round == nil end)
  end

  def played_cards(cards) do
    Enum.filter(cards, fn card -> card.played_in_round != nil end)
  end

  def scoring_cards(cards, number_of_players) do
    Enum.filter(cards, fn card -> card.played_in_round != nil && Enum.count(card.votes) > (number_of_players - 1) / 2 end)
  end

  def lead_suit_cards(cards) do
    Enum.group_by(cards, fn card -> card.played_in_round end) # Convert to map where {round, [played_cards]}
      |> Map.new(fn {round, played_cards} -> {round, Enum.sort_by(played_cards, &(&1.updated_at))} end) # Sort played cards in rounds by when played
      |> Enum.flat_map(fn {_round, ordered_played_cards} ->
        lead_card = List.first(ordered_played_cards)

        Enum.filter(ordered_played_cards, fn card ->
          same_suit?(card, lead_card) or card.card.value in ["JokerA", "JokerB"] or trump_card?(card)
        end)
      end) # Back to a list of just the lead suit cards in each round (plus jokers and trump cards)
  end

  def all_dealt_cards(game) do
    Enum.reduce(game.players, [], fn player, cards -> player.dealt_cards ++ cards end)
  end

  def ordered_cards_played_in_round(game, round) do
    all_dealt_cards(game)
      |> Enum.filter(fn card -> card.played_in_round == round end)
      |> Enum.sort_by(&(&1.updated_at))
  end
end
