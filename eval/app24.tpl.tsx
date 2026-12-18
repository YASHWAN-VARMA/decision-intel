import React from 'react';
import { Bullets, Callout, Closing, Facts, FileCard, Group, Header, KeySentence, Paragraph, Row, Rows } from '@instinct/files';

type CaseRow = {
    n: number; name: string; domain: string; recorded: string; predicted: string; hit: boolean;
    overlap: boolean | null; appNet: string; conf: number; flagged: boolean;
};

const cases: CaseRow[] = [
__ROWS__
];

const rule: string[] = __RULE__;
const readme: string = __README__;

export function App() {
    const hits = cases.filter((c) => c.hit).length;
    return <FileCard>
        <Header
            title="Delphic got 11 of 24 outcomes right"
            fact="24 held-out cases, 18 Dec 2026"
            intro="Twenty-four decisions the app had never seen, each scored against what the case record says happened. Its direction call landed on 11, which is chance. What it does do is name who ends up worse off, and say which way it thinks each group leans."
        />
        <Group label="The numbers" heading>
            <Facts items={[
                { label: 'Direction of the main affected group', value: `${hits} of ${cases.length}, 46 per cent` },
                { label: 'First eight cases (runs 1 to 3)', value: '5 of 8' },
                { label: 'Sixteen added later', value: '6 of 16' },
                { label: 'Without the flagged MGNREGA case', value: '10 of 23' },
                { label: 'Recorded losers named among predicted losers', value: '14 of 15' },
                { label: "The app's own stated net direction", value: '18 of 24' },
            ]} />
            <KeySentence>On twenty-four cases the pre-registered direction call is indistinguishable from chance. The app's own stated direction and its named losers do much better, and that gap is about the measuring instrument as much as the forecast.</KeySentence>
        </Group>
        <Group label="What the larger sample says" heading>
            <Paragraph>Does the larger sample support the direction call? No. Eleven of twenty-four is what a coin would produce (one-sided p = 0.42 for eleven or fewer), and the sixteen cases added later score worse than the first eight, 6 of 16 against 5 of 8. The earlier 5 of 8 was very likely luck, and this page replaces it as the headline.</Paragraph>
            <Paragraph>What does hold up is who loses. The app named a recorded loser in fourteen of the fifteen cases that have one, across both halves of the set. It is also better at stating a direction than the rater is at reading one: its own net direction agrees with the record in eighteen of twenty-four, where the blind rater, seeing only the benefit and disadvantage lists, managed eleven. That gap is an instrument problem, not a second forecast: a one-sided entry still gets one benefit and one disadvantage, and the rater calls that mixed.</Paragraph>
            <Paragraph>So the honest reading is that the forecast is better than 11 of 24 suggests and worse than the earlier 5 of 8 suggested. Neither number should be quoted as the accuracy of the app until a run preregisters the app's own stated direction as the headline and keeps the rater as the cross-check. This set does not do that, because its rule was fixed before that field existed.</Paragraph>
        </Group>
        <Group label="The rule, fixed before any of the twenty-four outcomes were read" heading>
            <Bullets items={rule} />
        </Group>
        <Group label="All twenty-four cases" heading>
            <Rows>
                {cases.map((c) => <Row key={c.name} number={c.n} name={c.name} detail={`${c.domain}. Recorded ${c.recorded}; predicted ${c.predicted}.`} value={c.hit ? 'Hit' : 'Miss'} />)}
            </Rows>
        </Group>
        <Group label="What this does and does not show" heading>
            <Paragraph>It shows what the app does on twenty-four documented decisions it had not been given, scored the same way each time, with every case withheld from its retrieval corpus. It does not show that the app predicts decisions it has not seen: all twenty-four are historical and well documented, so the model may know them from training.</Paragraph>
            <Paragraph>One case is not a blind test. in-mgnrega-2005 is the same decision under a second id as ind-mngrega-2005, which stayed in the 47-case corpus and was retrieved as that case's closest comparable. Its result is kept and flagged, and the numbers are given with and without it: 11 of 24 with, 10 of 23 without, and the sixteen added later 6 of 16 with, 5 of 15 without.</Paragraph>
            <Paragraph>Four of the sixteen needed a technical retry after a stage came back degraded (China's household contracts, the Green Revolution, Prohibition, France's 35-hour week); each retry is kept beside its first attempt. One provider 503 and one malformed rater reply interrupted the run; neither was a rate limit.</Paragraph>
            <Paragraph>Nothing here tests calibration, and nothing tests the product's intended use, an analyst describing a live decision.</Paragraph>
        </Group>
        <Group label="For the README" heading>
            <Callout title="Paste-ready, or edit the number" tone="note">{readme}</Callout>
        </Group>
        <Closing>Runs 1 to 3 on main at c568686, 37bf099 and b22469e; the extension at b22469e with the same corpus and rule, 18 Dec 2026. Analyses, blind ratings and scoring tables for every run are in eval/.</Closing>
    </FileCard>;
}
