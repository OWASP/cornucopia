import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { AsvsService } from './asvsService';
import fs from 'fs';
import * as yaml from 'js-yaml';

vi.mock('fs');
vi.mock('js-yaml');

describe('AsvsService tests', () => {
    beforeEach(() => {
        AsvsService.clear();
        vi.clearAllMocks();
    });

    afterEach(() => {
        AsvsService.clear();
    });

    describe('getAsvsData', () => {
        it('should load and return ASVS data for webapp 3.0', () => {
            const mockYamlContent = `
1.1.1:
  capec_codes:
    - '120'
  description: Verify security requirements.
  level: '1'
`;
            const mockParsedData = {
                '1.1.1': {
                    capec_codes: ['120'],
                    description: 'Verify security requirements.',
                    level: '1'
                }
            };

            vi.mocked(fs.readFileSync).mockReturnValue(mockYamlContent);
            vi.mocked(yaml.load).mockReturnValue(mockParsedData);

            const result = AsvsService.getAsvsData('webapp', '3.0');

            expect(result['1.1.1']).toEqual({
                capec_codes: ['120'],
                description: 'Verify security requirements.',
                level: '1'
            });
        });

        it('should return cached data on subsequent calls', () => {
            const mockParsedData = {
                '1.1.1': {
                    capec_codes: ['120'],
                    description: 'Cached entry',
                    level: '1'
                }
            };

            vi.mocked(fs.readFileSync).mockReturnValue('1.1.1: {}');
            vi.mocked(yaml.load).mockReturnValue(mockParsedData);

            const result1 = AsvsService.getAsvsData('webapp', '3.0');
            const result2 = AsvsService.getAsvsData('webapp', '3.0');

            expect(fs.readFileSync).toHaveBeenCalledTimes(1);
            expect(result1).toBe(result2);
        });

        it('should cache different edition-version combinations separately', () => {
            const mockData1 = {
                '1.1.1': { capec_codes: ['120'], description: 'WebApp ASVS', level: '1' }
            };
            const mockData2 = {
                '2.1.1': { capec_codes: ['126'], description: 'Companion ASVS', level: '2' }
            };

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce('1.1.1: {}')
                .mockReturnValueOnce('2.1.1: {}');
            vi.mocked(yaml.load)
                .mockReturnValueOnce(mockData1)
                .mockReturnValueOnce(mockData2);

            const result1 = AsvsService.getAsvsData('webapp', '3.0');
            const result2 = AsvsService.getAsvsData('companion', '1.0');

            expect(result1['1.1.1'].description).toBe('WebApp ASVS');
            expect(result2['2.1.1'].description).toBe('Companion ASVS');
        });

        it('should return empty object on file read error', () => {
            vi.mocked(fs.readFileSync).mockImplementation(() => {
                throw new Error('File not found');
            });
            const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

            const result = AsvsService.getAsvsData('webapp', '3.0');

            expect(result).toEqual({});
            expect(consoleErrorSpy).toHaveBeenCalledWith(
                expect.stringContaining('Failed to load ASVS data for webapp-3.0'),
                expect.any(Error)
            );
            consoleErrorSpy.mockRestore();
        });

        it('should return empty object on YAML parse error', () => {
            vi.mocked(fs.readFileSync).mockReturnValue('invalid: yaml: :');
            vi.mocked(yaml.load).mockImplementation(() => {
                throw new Error('YAML parse error');
            });
            const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

            const result = AsvsService.getAsvsData('webapp', '3.0');

            expect(result).toEqual({});
            expect(consoleErrorSpy).toHaveBeenCalled();
            consoleErrorSpy.mockRestore();
        });
    });

    describe('clear', () => {
        it('should clear the cached ASVS data', () => {
            vi.mocked(fs.readFileSync).mockReturnValue('1.1.1: {}');
            vi.mocked(yaml.load).mockReturnValue({
                '1.1.1': { capec_codes: [], description: 'Test', level: '1' }
            });

            AsvsService.getAsvsData('webapp', '3.0');
            expect(fs.readFileSync).toHaveBeenCalledTimes(1);

            AsvsService.clear();

            AsvsService.getAsvsData('webapp', '3.0');
            expect(fs.readFileSync).toHaveBeenCalledTimes(2);
        });
    });
});
