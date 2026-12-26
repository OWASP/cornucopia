defmodule CopiWeb.PlayerLive.Show do
  use CopiWeb, :live_view
  use Phoenix.Component

  require Logger
  import Ecto.Query

  alias Copi.Cornucopia.Player
  alias Copi.Cornucopia.Game
  alias Copi.Cornucopia.DealtCard
  alias CopiWeb.PlayerHandoff
  alias CopiWeb.PlayerSessions
  alias CopiWeb.Resilience

  defmodule BadPlayerID do
    defexception message: "Invalid player ID format", plug_status: 400
  end

  @impl true
  def mount(_params, session, socket) do
    ip = socket.assigns[:client_ip] || Map.get(session, "client_ip") || Copi.IPHelper.get_ip_from_socket(socket)
    {:ok,
     socket
     |> assign(:client_ip, ip)
     |> assign(:player_sessions, session["resume_player_session"])
     |> assign(:handoff_url, nil)}
  end

  @impl true
  def handle_params(%{"game_id" => game_id, "id" => player_id} = params, _, socket) do
    with :ok <- validate_ulid_format(game_id),
         :ok <- validate_ulid_format(player_id) do
      if authorized_player_url?(socket, params) do
        case player_module().find(player_id) do
          {:ok, %{game_id: ^game_id} = player} ->
            case game_module().find(game_id) do
              {:ok, game} ->
                CopiWeb.Endpoint.subscribe(topic(game_id))

                {:noreply,
                 socket
                 |> assign(:game, game)
                 |> assign(:player, player)
                 |> assign(:player_load_retry_count, 0)}

              {:error, :not_found} ->
                {:noreply,
                 socket
                 |> put_flash(:error, "Game not found.")
                 |> redirect(to: "/games")}

              {:error, reason} ->
                handle_transient_player_load_failure(socket, params, reason)
            end

          {:ok, _player} ->
            redirect_finished_game_or_public(socket, game_id)

          {:error, :not_found} ->
            raise Ecto.NoResultsError, queryable: Player

          {:error, reason} ->
            handle_transient_player_load_failure(socket, params, reason)
        end
      else
        redirect_to_public_game(socket, game_id)
      end
    else
      :invalid_format ->
        raise BadPlayerID
    end
  end

  @impl true
  def handle_info({:retry_player_show_load, params}, socket) when is_map(params) do
    handle_params(params, nil, socket)
  end

  def handle_info({:retry_player_show_load, player_id}, socket) when is_binary(player_id) do
    handle_params(
      %{
        "game_id" => socket.assigns.game.id,
        "id" => player_id
      },
      nil,
      socket
    )
  end

  @impl true
  def handle_info(%{topic: _message_topic, event: "game:updated", payload: updated_game}, socket) do
    case player_module().find(socket.assigns.player.id) do
      {:ok, updated_player} ->
        {:noreply, socket |> assign(:game, updated_game) |> assign(:player, updated_player)}
      {:error, _reason} ->
        {:noreply, socket}
    end
  end

  @impl true
  def handle_info({:proceed_to_next_round, expected_round}, socket) do
    game = socket.assigns.game

    cond do
      is_nil(game.started_at) ->
        {:noreply, socket}

      not is_nil(game.finished_at) ->
        {:noreply, socket}

      true ->
        result =
          Copi.Repo.transaction(fn ->
            case Copi.Repo.get(from(g in Game, lock: "FOR UPDATE"), game.id) do
              nil ->
                Copi.Repo.rollback(:game_not_found)

              %Game{started_at: nil} ->
                Copi.Repo.rollback(:unstarted)

              %Game{finished_at: finished_at} when not is_nil(finished_at) ->
                Copi.Repo.rollback(:finished)

              %Game{rounds_played: rounds_played, round_open: round_open} = locked_game ->
                if rounds_played == expected_round and round_open == false do
                  advance_round_in_tx(locked_game)
                else
                  Copi.Repo.rollback(:stale_round)
                end
            end
          end)

        case result do
          {:ok, _updated_game} ->
            {:ok, updated_game} = game_module().find(game.id)
            CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
            {:noreply, assign(socket, :game, updated_game)}

          _ ->
            {:noreply, socket}
        end
    end
  end

  @impl true
  def handle_event("next_round", params, socket) do
    game = socket.assigns.game
    player = socket.assigns.player

    cond do
      is_nil(game.started_at) ->
        Logger.warning("next_round attempt on unstarted game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has not started yet")}

      not is_nil(game.finished_at) ->
        Logger.warning("next_round attempt on finished game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has already ended")}

      true ->
        case parse_round_param(params, game.rounds_played) do
          {:ok, expected_round} ->
            result =
              Copi.Repo.transaction(fn ->
                case Copi.Repo.get(from(g in Game, lock: "FOR UPDATE"), game.id) do
                  nil ->
                    Copi.Repo.rollback(:game_not_found)

                  %Game{started_at: nil} ->
                    Copi.Repo.rollback(:unstarted)

                  %Game{finished_at: finished_at} when not is_nil(finished_at) ->
                    Copi.Repo.rollback(:finished)

                  %Game{rounds_played: rounds_played} when rounds_played != expected_round ->
                    :ignore

                  %Game{} = locked_game ->
                    {:ok, fresh_game} = game_module().find(locked_game.id)

                    if round_open?(fresh_game) do
                      if Copi.Cornucopia.Game.can_continue_round?(fresh_game) do
                        if locked_game.round_open do
                          case Copi.Cornucopia.update_game(locked_game, %{round_open: false}) do
                            {:ok, _} -> {:proceed_delayed, locked_game.rounds_played}
                            {:error, changeset} -> Copi.Repo.rollback({:update_failed, changeset})
                          end
                        else
                          {:proceed_delayed, locked_game.rounds_played}
                        end
                      else
                        :ignore
                      end
                    else
                      advance_round_in_tx(locked_game)
                      :proceed_direct
                    end
                end
              end)

            case result do
              {:ok, {:proceed_delayed, round}} ->
                Process.send_after(self(), {:proceed_to_next_round, round}, 100)
                {:noreply, assign(socket, :game, game)}

              {:ok, :proceed_direct} ->
                {:ok, updated_game} = game_module().find(game.id)
                CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
                {:noreply, assign(socket, :game, updated_game)}

              {:ok, :ignore} ->
                {:noreply, socket}

              {:error, :unstarted} ->
                Logger.warning("next_round attempt on unstarted game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
                {:noreply, socket |> put_flash(:error, "Game has not started yet")}

              {:error, :finished} ->
                Logger.warning("next_round attempt on finished game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
                {:noreply, socket |> put_flash(:error, "Game has already ended")}

              {:error, :game_not_found} ->
                Logger.warning("Game not found during next_round: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
                {:noreply, socket |> put_flash(:error, "Game not found. Please refresh and try again.")}

              {:error, {:update_failed, _changeset}} ->
                {:noreply, socket |> put_flash(:error, "Unable to advance round. Please try again.")}
            end

          :error ->
            {:noreply, socket}
        end
    end
  end

  defp advance_round_in_tx(locked_game) do
    Copi.Repo.delete_all(from cv in Copi.Cornucopia.ContinueVote, where: cv.game_id == ^locked_game.id)

    {:ok, fresh_game} = game_module().find(locked_game.id)
    attrs = %{rounds_played: fresh_game.rounds_played + 1, round_open: true}

    attrs =
      if last_round?(fresh_game) do
        Map.put(attrs, :finished_at, DateTime.truncate(DateTime.utc_now(), :second))
      else
        attrs
      end

    case Copi.Cornucopia.update_game(locked_game, attrs) do
      {:ok, updated_game} -> updated_game
      {:error, changeset} -> Copi.Repo.rollback({:update_failed, changeset})
    end
  end

  @impl true
  def handle_event("toggle_continue_vote", params, socket) do
    game = socket.assigns.game
    player = socket.assigns.player

    cond do
      is_nil(game.started_at) ->
        Logger.warning("Continue vote attempt on unstarted game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has not started yet")}

      not is_nil(game.finished_at) ->
        Logger.warning("Continue vote attempt on finished game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has already ended")}

      true ->
        with {:ok, expected_round} <- parse_round_param(params, game.rounds_played),
             {:ok, action} <- parse_continue_action(params, game, player) do
          result =
            Copi.Repo.transaction(fn ->
              case Copi.Repo.get(from(g in Game, lock: "FOR UPDATE"), game.id) do
                nil ->
                  Copi.Repo.rollback(:game_not_found)

                %Game{started_at: nil} ->
                  Copi.Repo.rollback(:unstarted)

                %Game{finished_at: finished_at} when not is_nil(finished_at) ->
                  Copi.Repo.rollback(:finished)

                %Game{rounds_played: rounds_played} when rounds_played != expected_round ->
                  :stale_round

                %Game{} = locked_game ->
                  if action == "remove" do
                    {n, _} =
                      Copi.Repo.delete_all(
                        from cv in Copi.Cornucopia.ContinueVote,
                          where: cv.player_id == ^player.id and cv.game_id == ^locked_game.id
                      )

                    Logger.debug("Removed #{n} continue vote(s) for player_id: #{player.id}, game_id: #{locked_game.id}")
                  else
                    case Copi.Repo.insert(
                           %Copi.Cornucopia.ContinueVote{player_id: player.id, game_id: locked_game.id},
                           on_conflict: :nothing,
                           conflict_target: [:player_id, :game_id]
                         ) do
                      {:ok, _vote} ->
                        Logger.debug("Continue vote added for player_id: #{player.id}, game_id: #{locked_game.id}")

                      {:error, changeset} ->
                        Logger.warning("Continue vote failed for player_id: #{inspect(player.id)}, game_id: #{inspect(locked_game.id)}, errors: #{inspect(changeset.errors)}")
                    end
                  end
              end
            end)

          case result do
            {:ok, :stale_round} ->
              {:noreply, socket}

            {:ok, _} ->
              {:ok, updated_game} = game_module().find(game.id)
              CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
              {:noreply, assign(socket, :game, updated_game)}

            {:error, :unstarted} ->
              Logger.warning("Continue vote attempt on unstarted game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
              {:noreply, socket |> put_flash(:error, "Game has not started yet")}

            {:error, :finished} ->
              Logger.warning("Continue vote attempt on finished game: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
              {:noreply, socket |> put_flash(:error, "Game has already ended")}

            {:error, :game_not_found} ->
              Logger.warning("Game not found during continue vote: player_id: #{inspect(player.id)}, game_id: #{inspect(game.id)}")
              {:noreply, socket |> put_flash(:error, "Game not found. Please refresh and try again.")}
          end
        else
          :error ->
            {:noreply, socket}
        end
    end
  end

  defp parse_round_param(%{"round" => round}, _default_round) when is_binary(round) do
    case Integer.parse(round) do
      {parsed, ""} when parsed >= 0 -> {:ok, parsed}
      _ -> :error
    end
  end

  defp parse_round_param(%{"round" => _}, _default_round), do: :error
  defp parse_round_param(_params, default_round), do: {:ok, default_round}

  defp parse_continue_action(%{"action" => action}, _game, _player) when action in ["add", "remove"] do
    {:ok, action}
  end

  defp parse_continue_action(%{"action" => _}, _game, _player), do: :error

  defp parse_continue_action(_params, game, player) do
    {:ok, if(Copi.Cornucopia.Game.has_continue_vote?(game, player), do: "remove", else: "add")}
  end

  @impl true
  def handle_event("share_hand", _params, socket) do
    token = PlayerHandoff.sign(socket.assigns.game.id, socket.assigns.player.id)
    handoff_url = "#{socket.endpoint.url()}/player-handoffs/#{URI.encode(token)}"

    {:noreply, assign(socket, :handoff_url, handoff_url)}
  end

  @impl true
  def handle_event("toggle_vote", %{"dealt_card_id" => dealt_card_id}, socket) do
    # Parse dealt_card_id defensively - it comes from client params
    case Integer.parse(dealt_card_id) do
      {card_id, ""} ->
        # Successfully parsed entire string as integer
        handle_toggle_vote(card_id, socket)

      _ ->
        # Failed to parse as integer or had trailing characters
        Logger.warning("Invalid dealt_card_id format received: #{inspect(dealt_card_id)}")
        {:noreply, socket |> put_flash(:error, "Invalid card format. Please refresh and try again.")}
    end
  end

  defp handle_toggle_vote(card_id, socket) do
    game = socket.assigns.game
    player = socket.assigns.player

    cond do
      is_nil(game.started_at) ->
        Logger.warning("Voting attempt on unstarted game: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has not started yet")}

      not is_nil(game.finished_at) ->
        Logger.warning("Voting attempt on finished game: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
        {:noreply, socket |> put_flash(:error, "Game has already ended")}

      true ->
        case dealt_card_module().find(card_id) do
          {:ok, dealt_card} ->
            game_card_ids =
              game.players
              |> Enum.flat_map(fn p -> p.dealt_cards end)
              |> Enum.map(fn dc -> dc.id end)

            if dealt_card.id in game_card_ids and dealt_card.player_id != player.id do
              result =
                Copi.Repo.transaction(fn ->
                  case Copi.Repo.get(from(g in Game, lock: "FOR UPDATE"), game.id) do
                    nil ->
                      Copi.Repo.rollback(:game_not_found)

                    %Game{started_at: nil} ->
                      Copi.Repo.rollback(:unstarted)

                    %Game{finished_at: finished_at} when not is_nil(finished_at) ->
                      Copi.Repo.rollback(:finished)

                    %Game{} ->
                      vote = get_vote(dealt_card, player)

                      if vote do
                        case Copi.Repo.delete_all(
                               from v in Copi.Cornucopia.Vote,
                                 where: v.player_id == ^player.id and v.dealt_card_id == ^card_id
                             ) do
                          {0, _} ->
                            Logger.debug("Vote already removed (race), player_id: #{player.id}, dealt_card_id: #{card_id}, game_id: #{game.id}")
                            :vote_already_removed

                          {n, _} ->
                            Logger.debug("Removed #{n} vote(s) for player_id: #{player.id}, dealt_card_id: #{card_id}, game_id: #{game.id}")
                            :vote_removed
                        end
                      else
                        case Copi.Repo.insert(
                               %Copi.Cornucopia.Vote{dealt_card_id: card_id, player_id: player.id},
                               on_conflict: :nothing,
                               conflict_target: [:player_id, :dealt_card_id]
                             ) do
                          {:ok, %{id: nil}} ->
                            Logger.debug("Vote already exists (race), player_id: #{player.id}, dealt_card_id: #{card_id}, game_id: #{game.id}")
                            :vote_already_exists

                          {:ok, _vote} ->
                            Logger.debug("Vote added successfully for player_id: #{player.id}, dealt_card_id: #{card_id}, game_id: #{game.id}")
                            :vote_added

                          {:error, changeset} ->
                            Logger.warning("Voting failed for player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}, errors: #{inspect(changeset.errors)}")
                            Copi.Repo.rollback({:insert_failed, changeset})
                        end
                      end
                  end
                end)

              case result do
                {:ok, _action} ->
                  {:ok, updated_game} = game_module().find(game.id)
                  CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
                  {:noreply, assign(socket, :game, updated_game)}

                {:error, :unstarted} ->
                  Logger.warning("Voting attempt on unstarted game: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
                  {:noreply, socket |> put_flash(:error, "Game has not started yet")}

                {:error, :finished} ->
                  Logger.warning("Voting attempt on finished game: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
                  {:noreply, socket |> put_flash(:error, "Game has already ended")}

                {:error, :game_not_found} ->
                  Logger.warning("Game not found during voting: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
                  {:noreply, socket |> put_flash(:error, "Game not found. Please refresh and try again.")}

                {:error, {:insert_failed, _changeset}} ->
                  {:noreply, socket |> put_flash(:error, "Unable to record vote. Please try again.")}
              end
            else
              Logger.warning("Unauthorized vote attempt: player_id: #{inspect(player.id)}, dealt_card_id: #{inspect(card_id)}, game_id: #{inspect(game.id)}")
              {:noreply, socket |> put_flash(:error, "Invalid card selection")}
            end

          {:error, :not_found} ->
            Logger.debug("Vote attempt with missing dealt_card_id=#{inspect(card_id)} for player_id=#{inspect(player.id)}, game_id=#{inspect(game.id)}")
            {:noreply, socket |> put_flash(:error, "Card not found. Please refresh and try again.")}

          {:error, reason} ->
            Logger.debug("Transient dealt card lookup failure for dealt_card_id=#{inspect(card_id)}, player_id=#{inspect(player.id)}, game_id=#{inspect(game.id)}, reason=#{inspect(reason)}")
            {:noreply, socket |> put_flash(:error, "Temporary issue loading card. Please try again.")}
        end
    end
  end

  def topic(game_id) do
    "game:#{game_id}"
  end

  def ordered_cards(cards) do
    Enum.sort_by(cards, &(&1.card.id))
  end

  def unplayed_cards(cards) do
    Enum.filter(cards, fn card -> card.played_in_round in [0, nil] end)
  end

  def played_cards(cards, round) do
    Enum.filter(cards, fn card -> card.played_in_round == round end)
  end

  def card_played_in_round(cards, round) do
    Enum.find(cards, fn card -> card.played_in_round == round end)
  end

  def player_first(players, player) do
    Enum.sort_by(players, &(&1.id != player.id))
  end

  def round_open?(game) do
    latest_round = game.rounds_played + 1

    players_still_to_play = game.players |> Enum.filter(fn player -> Enum.find(player.dealt_cards, fn card -> card.played_in_round == latest_round end) == nil end)

    Enum.count(players_still_to_play) > 0
  end

  def round_closed?(game) do
    !round_open?(game)
  end

  def last_round?(game) do
    players_with_no_cards = game.players |> Enum.filter(fn player -> Enum.find(player.dealt_cards, fn card -> card.played_in_round == nil end) == nil end)

    Enum.count(players_with_no_cards) > 0
  end

  def get_vote(dealt_card, player) do
    Enum.find(dealt_card.votes, fn vote -> vote.player_id == player.id end)
  end

  def display_game_session(edition) do
    case edition do
      "webapp" -> "Cornucopia Web Session:"
      "ecommerce" -> "Cornucopia Web Session:"
      "mobileapp" -> "Cornucopia Mobile Session:"
      "masvs" -> "Cornucopia Mobile Session:"
      "cumulus" -> "OWASP Cumulus Session:"
      "mlsec" -> "Elevation of MLSec Session:"
      "dbd" -> "Digital Benefits Deck Session:"
      _ -> "EoP Session:"
    end
  end

  defp handle_transient_player_load_failure(socket, params, reason) do
    player_id = params["id"]
    retry_count = socket.assigns[:player_load_retry_count] || 0

    Logger.debug("Transient player/game load failure in PlayerLive.Show for player_id=#{inspect(player_id)}, retry=#{retry_count}, reason=#{inspect(reason)}")

    cond do
      socket.assigns[:game] && socket.assigns[:player] && retry_count < Resilience.max_player_load_retries() ->
        Process.send_after(self(), {:retry_player_show_load, params}, Resilience.retry_delay_ms())

        {:noreply,
         socket
         |> assign(:player_load_retry_count, retry_count + 1)
         |> put_flash(:error, "Temporary issue loading player/game. Retrying...")}

      socket.assigns[:game] && socket.assigns[:player] ->
        {:noreply,
         socket
         |> assign(:player_load_retry_count, 0)
         |> put_flash(:error, "Temporary issue loading player/game. Please try again.")}

      true ->
        {:noreply,
         socket
         |> put_flash(:error, "Temporary issue loading player/game. Please try again.")
         |> redirect(to: "/games")}
    end
  end

  defp player_module do
    Application.get_env(:copi, :player_live_show_player_module, Player) || Player
  end

  defp game_module do
    Application.get_env(:copi, :player_live_show_game_module, Game) || Game
  end

  defp dealt_card_module do
    Application.get_env(:copi, :player_live_show_dealt_card_module, DealtCard) || DealtCard
  end

  defp authorized_player_url?(socket, %{"game_id" => game_id, "id" => player_id}) do
    PlayerSessions.authorized?(socket.assigns.player_sessions, game_id, player_id)
  end

  defp redirect_finished_game_or_public(socket, game_id) do
    case game_module().find(game_id) do
      {:ok, %{finished_at: finished_at}} when not is_nil(finished_at) ->
        {:noreply,
         socket
         |> put_flash(:info, "This game has finished. Showing the game summary.")
         |> redirect(to: "/games/#{game_id}")}

      _ ->
        redirect_to_public_game(socket, game_id)
    end
  end

  defp redirect_to_public_game(socket, game_id) do
    {:noreply,
     socket
     |> put_flash(:error, "This player link is not available in this browser session.")
     |> redirect(to: "/games/#{game_id}")}
  end

  defp validate_ulid_format(id) when is_binary(id) do
    case String.length(id) do
      26 ->
        case Ecto.ULID.cast(id) do
          {:ok, _} -> :ok
          :error -> :invalid_format
        end

      _ ->
        :invalid_format
    end
  end

  defp validate_ulid_format(_), do: :invalid_format

end
