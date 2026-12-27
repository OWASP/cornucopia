<script>
    import Metadata from "$lib/components/metadata.svelte";
    import { Text } from "$lib/utils/text";
    import SvelteMarkdown from "svelte-markdown";
    import { resolve } from "$app/paths";
    import { formatBlogpostTitle } from "../../../domain/blogpost/blogpost";
    /** @type {{data: any}} */
    let { data } = $props();
</script>
{#if data.metadata}<Metadata metadata={data.metadata} />{/if}
<div>
<div class="container">
    <div class="left">
        <img class="profile-picture" alt="OWASP Cornucopia - {data.author.name}" title="OWASP Cornucopia new author: {data.author.name}" src="/data/author/{data.author.name}/profile-picture.jpg"/>
    </div>
    <div class="right">
        <table>
            <tbody>
            {#if data.author.linkedin}
            <tr>
                <td>
                    <img alt="linkedin logo" title="linkedin logo" class="icon" src="/icons/linkedin.png"/>
                </td>
                <td>
                    <a target="_blank" rel="noopener external" href={data.author.linkedin}>LinkedIn</a>
                </td>
            </tr>
            {/if}

            {#if data.author.email}
            <tr>
                <td>
                    <img alt="email logo" title="email logo" class="icon" src="/icons/mail.png"/>
                </td>
                <td>
                    <a target="_blank" rel="noopener" href="mailto:{data.author.email}">Mail</a>
                </td>
            </tr>
            {/if}

            {#if data.author.website}
            <tr>
                <td>
                    <img alt="globe logo" title="globe logo" class="icon" src="/icons/globe.png"/>
                </td>
                <td>
                    <a target="_blank" rel="noopener external" href={data.author.website}>{Text.DisplayLink(data.author.website)}</a>
                </td>
            </tr>
            {/if}
            </tbody>
        </table>

    </div>
</div>

<SvelteMarkdown source={data.author.bio}></SvelteMarkdown>
<h2>All blogposts by this author:</h2>
    {#if data.blogposts.length == 0}
        <p>This author didn't publish yet</p>
    {:else}
        <ul>
            {#each data.blogposts as blogpost (blogpost.path)}
                <li>
                    <a href={resolve('/news/' + blogpost.path)}>{formatBlogpostTitle(blogpost)}</a>
                </li>
            {/each}
        </ul>
    {/if}
</div>
<style>
    .container
    {
        display: flex;
        flex-direction: row;
    }

    .icon
    {
        width : 1rem;
    }

    .profile-picture
    {
        display: block;
        width : 10rem;
        margin:auto;
        outline: 1px white solid
    }

    table
    {
        margin-left: 1rem;
    }
    @media (max-width: 767px) 
    {
        .container
        {
            margin: auto;
        }
        div
        {
            margin: 0rem 1rem;
        }
    }
</style>
