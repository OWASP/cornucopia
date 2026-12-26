defmodule CopiWeb.PlayerLive.Index do
  use CopiWeb, :live_view

  alias Copi.Cornucopia
  alias Copi.Cornucopia.Game
  alias Copi.Cornucopia.Player
  alias CopiWeb.PlayerSessions
  alias CopiWeb.Resilience

  require Logger

  @impl true
  def mount(%{"game_id" => game_id}, session, socket) do
    ip = socket.assigns[:client_ip] || Map.get(session, "client_ip") || Copi.IPHelper.get_ip_from_socket(socket)

    socket =
      socket
      |> assign(:client_ip, ip)
      |> assign(:player_sessions, Map.get(session, "resume_player_session"))
      |> assign(:session_started_at, DateTime.utc_now())

    case game_module().find_basic(game_id) do
      {:ok, game} ->
        if game.started_at do
          {:ok,
           socket
           |> put_flash(:error, "This game has already started. New players cannot join a game in progress.")
           |> redirect(to: ~p"/games")}
        else
          {:ok,
           socket
           |> assign(:game, game)
           |> assign(:players, list_players(game_id))
           |> assign(:game_load_retry_count, 0)}
        end

      {:error, :not_found} ->
        {:ok,
         socket
         |> put_flash(:error, "Game not found.")
         |> redirect(to: ~p"/games")}

      {:error, reason} ->
        Logger.debug("Transient game load failure in PlayerLive.Index mount for game_id=#{inspect(game_id)}, reason=#{inspect(reason)}")

        {:ok,
         socket
         |> put_flash(:error, "Temporary issue loading game. Please try again.")
         |> redirect(to: ~p"/games")}
    end
  end

  @impl true
  def handle_params(%{"game_id" => game_id} = params, _url, socket) do
    case game_module().find_basic(game_id) do
      {:ok, game} ->
        # V2.2: Also check in handle_params for LiveView navigation scenarios
        if game.started_at do
          {:noreply,
           socket
           |> put_flash(:error, "This game has already started. New players cannot join a game in progress.")
           |> redirect(to: ~p"/games")}
        else
          # Assign freshly loaded game and players for LiveView client-side navigations
          players = list_players(game_id)

          {:noreply,
           socket
           |> assign(:game, game)
           |> assign(:players, players)
           |> assign(:game_load_retry_count, 0)
           |> apply_action(socket.assigns.live_action, params)}
        end

      {:error, :not_found} ->
        {:noreply,
         socket
         |> put_flash(:error, "Game not found.")
         |> redirect(to: ~p"/games")}

      {:error, reason} ->
        retry_count = socket.assigns[:game_load_retry_count] || 0

        Logger.debug(
          "Transient game load failure in PlayerLive.Index handle_params for game_id=#{inspect(game_id)}, retry=#{retry_count}, reason=#{inspect(reason)}"
        )

        cond do
          socket.assigns[:game] && retry_count < Resilience.max_game_load_retries() ->
            Process.send_after(self(), {:retry_player_index_load, params}, Resilience.retry_delay_ms())

            {:noreply,
             socket
             |> assign(:game_load_retry_count, retry_count + 1)
             |> put_flash(:error, "Temporary issue loading game. Retrying...")}

          socket.assigns[:game] ->
            {:noreply,
             socket
             |> assign(:game_load_retry_count, 0)
             |> put_flash(:error, "Temporary issue loading game. Please try again.")}

          true ->
            {:noreply,
             socket
             |> put_flash(:error, "Temporary issue loading game. Please try again.")
             |> redirect(to: ~p"/games")}
        end
    end
  end

  @impl true
  def handle_info({:retry_player_index_load, params}, socket) do
    handle_params(params, nil, socket)
  end

  def handle_info(%{topic: "player_session:" <> _, event: "session:cleared"}, socket) do
    game_id = socket.assigns.game.id

    socket =
      case socket.assigns[:player] do
        %Player{id: player_id} ->
          assign(socket, :player_sessions, PlayerSessions.remove(socket.assigns[:player_sessions], game_id, player_id))

        _ ->
          socket
      end

    {:noreply,
     socket
     |> put_flash(:error, "This player link is not available in this browser session.")
     |> redirect(to: ~p"/games/#{game_id}")}
  end

  defp apply_action(socket, :edit, %{"game_id" => game_id, "id" => id}) do
    with :ok <- validate_ulid_format(id),
         true <- PlayerSessions.authorized?(socket.assigns[:player_sessions], game_id, id),
         {:ok, player} <- Cornucopia.get_player_in_game(game_id, id) do
      if connected?(socket) do
        CopiWeb.Endpoint.subscribe("player_session:#{game_id}:#{id}")
      end

      socket
      |> assign(:page_title, "Edit Player")
      |> assign(:player, player)
    else
      :invalid_format ->
        socket
        |> put_flash(:error, "Invalid player ID.")
        |> redirect(to: ~p"/games/#{game_id}")

      false ->
        socket
        |> put_flash(:error, "This player link is not available in this browser session.")
        |> redirect(to: ~p"/games/#{game_id}")

      {:error, :not_found} ->
        socket
        |> put_flash(:error, "Player not found.")
        |> redirect(to: ~p"/games/#{game_id}")
    end
  end

  defp apply_action(socket, :new, %{"game_id" => game_id}) do
    game = socket.assigns.game
    socket
    |> assign(:page_title, "You're joining the game: #{game.name}")
    |> assign(:player, %Player{game_id: game_id})
  end

  defp apply_action(socket, :index, _params) do
    socket
    |> assign(:page_title, "Listing Players")
    |> assign(:player, nil)
  end

  defp list_players(game_id) do
    Cornucopia.list_players(game_id)
  end

  defp game_module do
    Application.get_env(:copi, :player_live_index_game_module, Game) || Game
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
end
