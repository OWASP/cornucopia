defmodule CopiWeb.Layouts do
  use CopiWeb, :html


  embed_templates "layouts/*"

  attr :query_params, :map, default: nil

  def language_picker(assigns) do
    ~H"""
    <nav :if={CopiWeb.Locale.enabled?()} aria-label={gettext("Language")} class="mx-auto flex max-w-7xl justify-end gap-1 px-4 py-1 sm:px-6 lg:px-8">
      <a
        :for={{locale, name} <- CopiWeb.Locale.languages()}
        href={CopiWeb.Locale.link(@query_params, locale)}
        lang={locale}
        hreflang={locale}
        aria-current={locale == CopiWeb.Locale.current() && "true"}
        class="text-gray-300 hover:bg-gray-700 hover:text-white rounded-md px-2 py-1 text-xs sm:text-sm font-medium aria-[current=true]:bg-gray-900 aria-[current=true]:text-white"
      >{name}</a>
    </nav>
    """
  end
end
