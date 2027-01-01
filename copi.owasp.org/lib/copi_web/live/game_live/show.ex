defmodule CopiWeb.GameLive.Show do
  use CopiWeb, :live_view

  alias Copi.Cornucopia.Game
  alias Copi.Cornucopia.DealtCard
  alias CopiWeb.PlayerSessions
  alias CopiWeb.Resilience

  import Ecto.Query, only: [from: 2]

  require Logger

  @impl true
  def mount(params, session, socket) do
    ip = socket.assigns[:client_ip] || Map.get(session, "client_ip") || Copi.IPHelper.get_ip_from_socket(socket)
    resume_player_ids = resume_player_ids_for_game(session, params["game_id"])
    {:ok, socket |> assign(:client_ip, ip) |> assign(:resume_player_ids, resume_player_ids)}
  end

  def on_mount(:default, _params, _session, socket) do
    socket = attach_hook(socket, :current_path_hook, :handle_params, &put_uri_hook/3)
    {:cont, socket}
  end

  def put_uri_hook(_params, uri, socket), do: {:cont, assign(socket, uri: uri)}

  @impl true
  def handle_params(params, _, socket) do
    case game_module().find(params["game_id"]) do
      {:ok, game} ->
        CopiWeb.Endpoint.subscribe(topic(params["game_id"]))
        assign_game_and_round(socket, params, game)

      {:error, :not_found} ->
        {:noreply,
         socket
         |> put_flash(:error, gettext("Game not found."))
         |> redirect(to: "/games")}

      {:error, reason} ->
        retry_count = socket.assigns[:game_load_retry_count] || 0

        Logger.debug(
          "Transient game load failure for game_id=#{inspect(params["game_id"])}, retry=#{retry_count}, reason=#{inspect(reason)}"
        )

        cond do
          socket.assigns[:game] && retry_count < Resilience.max_game_load_retries() ->
            Process.send_after(self(), {:retry_game_load, params}, Resilience.retry_delay_ms())

            {:noreply,
             socket
             |> assign(:game_load_retry_count, retry_count + 1)
             |> put_flash(:error, gettext("Temporary issue loading game. Retrying..."))}

          socket.assigns[:game] ->
            {:noreply,
             socket
             |> assign(:game_load_retry_count, 0)
             |> put_flash(:error, gettext("Temporary issue loading game. Please try again."))}

          true ->
            {:noreply,
             socket
             |> put_flash(:error, gettext("Temporary issue loading game. Please try again."))
             |> redirect(to: "/games")}
        end
    end
  end

  @impl true
  def handle_info({:retry_game_load, params}, socket) do
    handle_params(params, nil, socket)
  end

  @impl true
  def handle_info(%{topic: message_topic, event: "game:updated", payload: updated_game}, socket) do
    cond do
      topic(updated_game.id) == message_topic ->
        current_round = if updated_game.finished_at do
          updated_game.rounds_played
        else
          updated_game.rounds_played + 1
        end
        {:noreply,
         socket
         |> assign_game(updated_game)
         |> assign(:requested_round, current_round)}

      true ->
        {:noreply, socket}
    end
  end

  defp assign_game_and_round(socket, params, game) do
    current_round = if game.finished_at do
      game.rounds_played
    else
      game.rounds_played + 1
    end

    round_result = if params["round"] in [nil, "current"] do
      {:ok, current_round}
    else
      Want.integer(params["round"], min: 1, max: current_round)
    end

    case round_result do
      {:ok, requested_round} ->
        {:noreply,
         socket
         |> assign_game(game)
         |> assign(:requested_round, requested_round)
         |> assign(:game_load_retry_count, 0)}

      {:error, _reason} ->
        {:noreply,
         socket
         |> assign_game(game)
         |> assign(:requested_round, current_round)
         |> assign(:game_load_retry_count, 0)
         |> put_flash(:error, gettext("Invalid round value. Showing current round instead."))}
    end
  end

  @impl true
  def handle_event("start_game", _, socket) do
    game = socket.assigns.game

    cond do
      game.started_at ->
        # Game already started, do nothing
        {:noreply, socket}

      length(game.players) < 3 ->
        # Minimum 3 players required (aligned with UI requirement)
        {:noreply,
         socket
         |> put_flash(:error, gettext("Cannot start game: At least 3 players are required to start."))
         |> assign(:game, game)}

      game.language not in Copi.Cornucopia.available_languages(game.edition, latest_version(game.edition)) ->
        {:noreply,
         socket
         |> put_flash(:error, gettext("Cannot start game: The cards are not available in the language of this game. Please create a new game."))
         |> assign(:game, game)}

      true ->
        # Valid player count (3+), proceed with game start
        repo = repo_module()

        # Claim the game start atomically before dealing cards so only one
        # concurrent start_game event can succeed; if any insert fails, the
        # transaction rolls back started_at and all dealt cards together.
        started_at = DateTime.truncate(DateTime.utc_now(), :second)

        transaction_result =
          repo.transaction(fn ->
            {claimed, _} =
              from(g in Game, where: g.id == ^game.id and is_nil(g.started_at))
              |> repo.update_all(set: [started_at: started_at])

            case claimed do
              0 ->
                repo.rollback(:already_started)

              1 ->
                # Reload players while holding the games row lock from update_all
                # so anyone who joined before the claim still receives cards.
                claimed_game =
                  case game_module().find(game.id) do
                    {:ok, g} -> g
                    {:error, reason} -> repo.rollback(reason)
                  end

                players = claimed_game.players
                player_count = length(players)

                if player_count < 3 do
                  repo.rollback(:too_few_players)
                end

                all_cards =
                  Copi.Cornucopia.list_cards_shuffled(
                    claimed_game.edition,
                    claimed_game.suits,
                    latest_version(claimed_game.edition),
                    claimed_game.language
                  )

                all_cards
                |> Enum.with_index()
                |> Enum.each(fn {card, i} ->
                  case repo.insert(%DealtCard{
                         card_id: card.id,
                         player_id: Enum.at(players, rem(i, player_count)).id
                       }) do
                    {:ok, _dealt_card} -> :ok
                    {:error, changeset} -> repo.rollback(changeset)
                  end
                end)

                case game_module().find(game.id) do
                  {:ok, updated_game} -> updated_game
                  {:error, reason} -> repo.rollback(reason)
                end
            end
          end)

        case transaction_result do
          {:ok, updated_game} ->
            CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
            {:noreply, assign(socket, :game, updated_game)}

          {:error, :already_started} ->
            case game_module().find(game.id) do
              {:ok, updated_game} ->
                assign_game_and_round(socket, %{"round" => "current"}, updated_game)

              {:error, _reason} ->
                {:noreply, socket}
            end

          {:error, :too_few_players} ->
            refreshed_socket =
              case game_module().find(game.id) do
                {:ok, refreshed_game} -> assign_game(socket, refreshed_game)
                {:error, _reason} -> socket
              end

            {:noreply,
             put_flash(
               refreshed_socket,
               :error,
               gettext("Cannot start game: At least 3 players are required to start.")
             )}

          {:error, _reason} ->
            {:noreply,
             socket
             |> put_flash(:error, gettext("Failed to start game due to a system error. Please try again."))
             |> assign(:game, game)}
        end
    end
  end

  def topic(game_id) do
    "game:#{game_id}"
  end

  @spec card_played_in_round(any, any) :: any
  def card_played_in_round(cards, round) do
    Enum.find(cards, fn card -> card.played_in_round == round end)
  end

  def display_game_session(edition) do
    case edition do
      "webapp" -> gettext("Cornucopia Web Session:")
      "ecommerce" -> gettext("Cornucopia Web Session:")
      "mobileapp" -> gettext("Cornucopia Mobile Session:")
      "mlsec" -> gettext("Elevation of MLSec Session:")
      "cumulus" -> gettext("OWASP Cumulus Session:")
      "masvs" -> gettext("Cornucopia Mobile Session:")
      "dbd" -> gettext("Digital Benefits Deck Session:")
      _ -> gettext("EoP Session:")
    end
  end

  def latest_version(edition) do
    case edition do
      "webapp" -> "3.0"
      "ecommerce" -> "1.22"
      "mobileapp" -> "2.0"
      "mlsec" -> "1.0"
      "cumulus" -> "1.1"
      "masvs" -> "2.0"
      "eop" -> "5.2"
      "dbd" -> "1.0"
      _ -> "1.0"
    end
  end

  defp game_module do
    Application.get_env(:copi, :game_live_show_game_module, Game) || Game
  end

  defp repo_module do
    Application.get_env(:copi, :game_live_show_repo_module, Copi.Repo) || Copi.Repo
  end

  defp assign_game(socket, game) do
    resume_player_ids = socket.assigns.resume_player_ids
    resume_players = Enum.filter(game.players, &(&1.id in resume_player_ids))

    socket
    |> assign(:game, game)
    |> assign(:resume_players, resume_players)
  end

  defp resume_player_ids_for_game(session, game_id) do
    session["resume_player_session"]
    |> PlayerSessions.player_ids_for_game(game_id)
    |> Enum.filter(&(match?({:ok, _}, Ecto.ULID.cast(&1))))
  end
end