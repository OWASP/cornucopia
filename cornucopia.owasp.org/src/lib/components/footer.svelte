<script lang="ts">
    import { onMount } from "svelte";
    import { renderers } from '#lib/components/renderers/renderers.ts';
    import SvelteMarkdown from "svelte-markdown";
    import { resolve } from "$app/paths";


    interface Props {
        timestamp: Date;
        content: string;
    }

    let { timestamp, content }: Props = $props();
    let timeAgo : string = $state('');

    function doOnMount()
    {
        let hours : number =  getHoursSince(timestamp);

        if(hours < 1)
        {
            let minutes = Math.ceil(hours * 60);

            timeAgo = ', or ' + minutes + ' minutes ago';
        } else if (hours > 1 && hours < 2) {
            timeAgo = ', or 1 hour ago';
        } else {
            timeAgo = ', or ' + Math.ceil(hours) + ' hours ago';
        }
    }

    function getCurrentDate() : string
    {
        return timestamp.toUTCString() 
    }

    function getHoursSince(input : Date) : number
    {
        let now = new Date()
        let difference = Math.abs(now.getTime() - input.getTime());
        let differenceInHours = difference / (1000 * 3600);
        return differenceInHours;
    }

    onMount(doOnMount)
</script>
<footer>
    <div class="flex-container">
        <div class="box">
            <p class="title">OWASP Cornucopia</p>
            {#if content != ''}
                <SvelteMarkdown renderers={renderers} source={content} />
            {/if}
        </div>
    </div>
    <p class="footer">OWASP and the OWASP logo are trademarks of the <a class="link-with-external-indicator" rel="noopener" href="https://owasp.org/">OWASP Foundation</a></p>
    <p class="footer">Last update was {getCurrentDate()}{timeAgo}</p>

    <p class="footer">
        <a href={resolve('about#License')}>Licensing information</a>
        |
        <a href={resolve('about#Acknowledgements')}>Acknowledgements</a>
        |
        <a href={resolve('questionsandanswers')}>Q & A</a>
        |
        <a href={resolve('roadmap')}>Roadmap</a>
    </p>

    <p class="footer">
        <a
            title="OWASP Foundation"
            class="link-with-external-indicator"
            rel="noopener"
            href="https://owasp.org/"
        >© OWASP Foundation</a>

        <span>{new Date().getFullYear()}</span>

        <a
            title="OWASP Cornucopia - RSS"
            class="link-with-external-indicator"
            href={resolve('rss.xml')}
        >
            <img class="rss" src="/images/rss.svg" alt="rss" />
        </a>

        <span>|</span>

        <a
            title="OWASP Cornucopia - Sitemap"
            class="link-with-external-indicator"
            href="https://cornucopia.owasp.org/sitemap.xml"
        >Sitemap</a>
    </p>
</footer>

<style>
    .footer
    {
        width : calc(100% - 2rem);
        text-align: center;
    }

    a
    {
        color:white;
        font-weight: bold;
        text-decoration: none;
        transition: var(--transition);
    }

    a:hover
    {
        opacity: 50%;
    }

    .title
    {
        font-size: 1.5rem;
        font-weight: bold;
    }

    p
    {
        color:var(--white);
        font-family: var(--font-body);
        margin-top:.5rem;
        margin-bottom:.5rem;
    }
    .box
    {
        color:var(--white);
        margin:1rem;
        flex:1;
    }

    .flex-container
    {
        display: flex;
        flex-direction: row;
        align-items: stretch;

    }
    footer
    {
        border-top: 1px solid var(--white);
        width : calc(100% - 2rem);
        background-color: var(--background);
        padding: 1rem;
    }
    img.rss
    {
        position: relative;
        top: 3px;
        height: 15px;
    }


    @media (max-width: 767px) 
    {
        .flex-container
        {
            flex-direction: column;
        }

        .box
        {
            width : 90%;
            margin-bottom: 2rem;
        }
    }
</style>
