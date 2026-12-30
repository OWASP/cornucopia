defmodule CopiWeb.PlayerLive.FormComponent do
  use CopiWeb, :live_component
  use Phoenix.Component

  alias Copi.Cornucopia
  alias Copi.RateLimiter

  @impl true
  def render(assigns) do
    ~H"""
    <div id="player-capability-exchange" phx-hook="ExchangePlayerCapability">
      <.header1>
        <%= @title %>
      </.header1>

      <.simple_form
        :if={@form}
        for={@form}
        id="player-form"
        phx-target={@myself}
        phx-change="validate"
        phx-submit="save"
      >
        <.input field={@form[:name]} type="text" label={gettext("Player Name")} />

        <input type="hidden" name={@form[:game_id].name} value={@form[:game_id].value} />

        <div class="border border-yellow-400 bg-yellow-50 text-yellow-800 rounded-md p-3 mt-2">
          <p class="text-sm">
            Please note: Avoid submitting sensitive and/or personal information to minimize the risk of data exfiltration due to accidental data exposure.
          </p>
          <p>
            Please read about:
          </p>
          <a href="/privacy" target="_blank" title="Privacy Notice" class="underline hover:no-underline">
            How we process your data
          </a>
        </div>

        <:actions>
          <.primary_button type="submit" phx-disable-with="Joining..." class="m-auto block py-2 px-4">
            <%= gettext("Join game") %>
          </.primary_button>
        </:actions>
      </.simple_form>
    </div>
    """
  end

  @impl true
  def update(%{player: nil} = assigns, socket) do
    {:ok, socket |> assign(assigns) |> assign(:form, nil)}
  end

  def update(%{player: player} = assigns, socket) do
    changeset = Cornucopia.change_player(player)

    {:ok,
     socket
     |> assign(assigns)
     |> assign_form(changeset)}
  end

  @impl true
  def handle_event("validate", %{"player" => player_params}, socket) do
    changeset =
      socket.assigns.player
      |> Cornucopia.change_player(player_params)
      |> Map.put(:action, :validate)

    {:noreply, assign_form(socket, changeset)}
  end

  @impl true
  def handle_event("save", %{"player" => player_params}, socket) do
    save_player(socket, socket.assigns.action, player_params)
  end

  defp assign_form(socket, %Ecto.Changeset{} = changeset) do
    assign(socket, :form, to_form(changeset))
  end

  defp save_player(socket, :edit, player_params) do
    player = socket.assigns.player

    if CopiWeb.PlayerSessions.authorized?(socket.assigns[:player_sessions], player.game_id, player.id) and
         session_valid?(socket.assigns[:session_started_at]) do
      case Cornucopia.update_player_in_unstarted_game(player, player_params) do
        {:ok, _player} ->
          {:noreply,
           socket
           |> put_flash(:info, "Player updated successfully")
           |> push_navigate(to: socket.assigns[:return_to] || socket.assigns[:patch])}

        {:error, :game_already_started} ->
          {:noreply,
           socket
           |> put_flash(:error, "This game has already started.")
           |> push_navigate(to: ~p"/games/#{player.game_id}")}

        {:error, :game_not_found} ->
          {:noreply,
           socket
           |> put_flash(:error, "Game not found.")
           |> push_navigate(to: ~p"/games")}

        {:error, :player_not_found} ->
          {:noreply,
           socket
           |> put_flash(:error, "Player not found.")
           |> push_navigate(to: ~p"/games/#{player.game_id}")}

        {:error, %Ecto.Changeset{} = changeset} ->
          {:noreply, assign_form(socket, changeset)}
      end
    else
      {:noreply,
       socket
       |> put_flash(:error, "This player link is not available in this browser session.")
       |> push_navigate(to: ~p"/games/#{player.game_id}")}
    end
  end

  defp save_player(socket, :new, player_params) do
    ip = socket.assigns[:client_ip] || {127, 0, 0, 1}
    game_id = player_params["game_id"]

    # V2.2: Re-fetch authoritative game state from DB at the trusted service layer
    # to prevent bypassing the UI check via direct form submission or race conditions
    case Cornucopia.Game.find(game_id) do
      {:ok, game} when game.started_at != nil ->
        {:noreply,
         socket
         |> put_flash(:error, "This game has already started. New players cannot join a game in progress.")
         |> push_navigate(to: ~p"/games/#{game_id}")}

      {:ok, _game} ->
        case RateLimiter.check_rate(ip, :player_creation) do
          {:ok, _remaining} ->
            case Cornucopia.create_player(player_params) do
              {:ok, player} ->
                {:ok, updated_game} = Cornucopia.Game.find(socket.assigns.player.game_id)
                CopiWeb.Endpoint.broadcast(topic(updated_game.id), "game:updated", updated_game)
                capability = CopiWeb.PlayerCapability.sign(player.game_id, player.id)

                {:noreply,
                 socket
                 |> assign(:game, updated_game)
                 |> push_event("exchange-player-capability", %{capability: capability})}

              {:error, :game_already_started} ->
                # V15.4: Race condition caught by transaction - game started between check and insert
                {:noreply,
                 socket
                 |> put_flash(:error, "This game has already started. New players cannot join a game in progress.")
                 |> push_navigate(to: ~p"/games")}

              {:error, %Ecto.Changeset{} = changeset} ->
                {:noreply, assign_form(socket, changeset)}
            end

          {:error, :rate_limit_exceeded} ->
            {:noreply,
             socket
             |> put_flash(:error, "Too many player creation attempts. Please try again later.")
             |> assign_form(Cornucopia.change_player(socket.assigns.player))}
        end

      {:error, _} ->
        {:noreply,
         socket
         |> put_flash(:error, "Game not found")
         |> push_navigate(to: ~p"/games")}
    end
  end

  defp session_valid?(nil), do: true

  defp session_valid?(%DateTime{} = started_at) do
    ttl = Application.get_env(:copi, :session_ttl_seconds)
    not is_integer(ttl) or DateTime.diff(DateTime.utc_now(), started_at, :second) < ttl
  end

  def topic(game_id) do
    "game:#{game_id}"
  end
end
