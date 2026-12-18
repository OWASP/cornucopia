import { DeckService } from '#lib/services/deckService.ts';
import { error, type RequestHandler } from '@sveltejs/kit';
import { CreController } from '$domain/cre/creController';

export const prerender = false;

export const GET: RequestHandler = ({ url }) => {
  const params = url.pathname.split('/');
  const edition =  params[params.length - 1];
  
  // V16.5: Fail securely by terminating handler on invalid edition
  if (!edition || !DeckService.hasEdition(edition)) {
    throw error(404, 'Edition not found. Only: ' + DeckService.getLatestEditions().join(', ') + ' are supported.');
  }

  return Response.json(
    {
      meta: {
        edition: CreController.getEditionName(edition),
        component: "cards",
        language: "en",
        languages: DeckService.getLanguages(edition),
        version: DeckService.getLatestVersion(edition),
      }
    },
    {
      headers: {
        'Content-Type': 'application/json'
      }
    }
  );
};
