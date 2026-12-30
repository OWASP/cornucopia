defmodule CopiWeb.GameLive.Index do
  use CopiWeb, :live_view
  use Phoenix.Component

  alias Copi.Cornucopia.Game
  alias CopiWeb.GameLive.GameFormHelpers

  @impl true
  def mount(_params, session, socket) do
    # V15.3.5: Use only existing, trusted IP values from assigns or session
    ip = socket.assigns[:client_ip] || Map.get(session, "client_ip")
    {:ok, assign(assign(socket, :client_ip, ip), :games, nil)}
  end

  @impl true
  def handle_params(params, _url, socket) do
    {:noreply, apply_action(socket, socket.assigns.live_action, params)}
  end

  defp apply_action(socket, :new, _params) do
    socket
    |> assign(:page_title, gettext("Create a new game"))
    |> assign(:game, %Game{})
  end

  defp apply_action(socket, :index, _params) do
    socket
    |> assign(:page_title, gettext("Listing Games"))
    |> assign(:game, %Game{})
  end

  @impl true
  def handle_info({:rate_limit_exceeded, new_state, message}, socket) do
    {:noreply,
     socket
     |> put_flash(:error, message)
     |> assign(:games, new_state)}
  end

  def handle_info({:update_parent, new_state}, socket) do
    {:noreply, assign(socket, :games, new_state)}
  end

  def selected_edition(%Ecto.Changeset{} = changeset) do
    changeset
    |> Ecto.Changeset.get_field(:edition)
    |> GameFormHelpers.normalize_edition()
  end

  def selected_edition(_), do: "webapp"

end
