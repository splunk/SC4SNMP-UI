import React, { act } from 'react';
import {expect, describe, jest, it, beforeEach} from '@jest/globals';
import api from "../api";
import {fireEvent, render, screen, within} from './custom_testing_lib/custom-testing-lib'
import "@testing-library/jest-dom"
import Manager from "../Manager";
import DiscoveryPage from "../pages/DiscoveryPage";
import {ButtonsContextProvider} from "../store/buttons-contx";
import {DiscoveryContextProvider} from "../store/discovery-contxt";
import {DiscoveryValidationContextProvider} from "../store/discovery-validation-contxt";
import {GroupContextProvider} from "../store/group-contxt";
import {InventoryContextProvider} from "../store/inventory-contxt";
import {MenuHeaderContxtProvider} from "../store/menu-header-contxt";
import {MockErrorsContextProvider} from "./mock_context_providers/MockErrorsContextProvider";

jest.mock("../styles/FontsStyles", () => ({ FontStyles: () => null }));

jest.mock("../api", () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
        post: jest.fn(),
        interceptors: {
            response: { use: jest.fn() },
        },
    },
}))

function renderPage(){
    return render(
        <MockErrorsContextProvider>
            <ButtonsContextProvider>
                <MenuHeaderContxtProvider>
                    <GroupContextProvider>
                        <InventoryContextProvider>
                            <DiscoveryContextProvider>
                                <DiscoveryValidationContextProvider>
                                    <DiscoveryPage/>
                                </DiscoveryValidationContextProvider>
                            </DiscoveryContextProvider>
                        </InventoryContextProvider>
                    </GroupContextProvider>
                </MenuHeaderContxtProvider>
            </ButtonsContextProvider>
        </MockErrorsContextProvider>
    );
}

const bannerText = /Discovery is disabled in Helm values/;

describe("DiscoveryPage", () => {
    beforeEach(() => {
        api.get.mockReset();
        api.post.mockReset();
    });

    const mockStatus = (status, results = () => Promise.resolve({data: []})) => api.get.mockImplementation((url, config) => {
        if (url === "/auth/status") { return Promise.resolve({data: {authEnabled: false}}); }
        if (url === "/discovery/status") { return status; }
        if (url === "/discovery/count" || url === "/profiles/count") { return Promise.resolve({data: 0}); }
        if (url.startsWith("/discovery/results/")) { return results(url, config); }
        return Promise.resolve({data: []});
    });

    it("shows a banner when discovery is disabled", async () => {
        mockStatus(Promise.resolve({data: {enabled: false}}));
        await act(async () => renderPage());
        expect(screen.getByText(bannerText)).toBeInTheDocument();
    });

    it("shows no banner when discovery is enabled", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}));
        await act(async () => renderPage());
        expect(screen.queryByText(bannerText)).not.toBeInTheDocument();
    });

    it("adds 16 pixels of space above and below the discovery notice", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}));
        await act(async () => renderPage());

        const notice = screen.getByDataTest("sc4snmp:discovery:info");
        const {paddingTop, paddingBottom} = window.getComputedStyle(notice.parentElement);
        expect(paddingTop).toBe("16px");
        expect(paddingBottom).toBe("16px");
    });

    it("shows no banner when the status request fails", async () => {
        mockStatus(Promise.reject(new Error("boom")));
        await act(async () => renderPage());
        expect(screen.queryByText(bannerText)).not.toBeInTheDocument();
    });

    it("warns before saving a subnet that exceeds the worker's configured budget", async () => {
        mockStatus(Promise.resolve({data: {enabled: true, scanWarningAddressCount: 2}}));
        await act(async () => render(<Manager />));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovery"})));
        fireEvent.click(screen.getByRole("button", {name: "Add network"}));
        const dialog = await screen.findByRole("dialog", {name: "Add network"});
        const network = within(dialog).getByPlaceholderText("10.0.0.0/24");

        fireEvent.change(network, {target: {value: "192.0.2.0/30"}});
        expect(within(dialog).queryByText(/may take longer to scan/)).not.toBeInTheDocument();
        fireEvent.change(network, {target: {value: "192.0.2.0/29"}});
        expect(within(dialog).getByText(/may take longer to scan/)).toBeInTheDocument();
        expect(api.post).not.toHaveBeenCalled();
    });

    it("paginates saved devices and resets the page when filtering by a retained entry", async () => {
        const lastSeen = "2026-11-26T12:30:00+00:00";
        const device = {
            _id: "sighting-1", key: "retired-lan", ip: "2001:db8::1", subnet: "2001:db8::/64",
            port: "161", version: "3", group: "routers", secret: "snmpv3-secret-name",
            community: "", lastSeen,
        };
        const sightings = [device, {...device, _id: "sighting-2", group: "lab", secret: null, lastSeen: null}];
        mockStatus(Promise.resolve({data: {enabled: false}}), (url, config) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["retired-lan"]}); }
            if (url === "/discovery/results/count") {
                return Promise.resolve({data: config.params.entry ? sightings.length : 21});
            }
            if (url === "/discovery/results/2/20") {
                return Promise.resolve({data: [{...device, _id: "other", ip: "10.0.0.1", key: "other-lan"}]});
            }
            return Promise.resolve({data: sightings});
        });

        await act(async () => renderPage());
        expect(screen.getByRole("tab", {name: "Discovery entries"})).toHaveAttribute("aria-selected", "true");
        expect(api.get).not.toHaveBeenCalledWith("/discovery/results/entries");

        fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"}));
        const resultsPanel = screen.getByRole("tabpanel", {name: "Discovered devices"});
        const table = await within(resultsPanel).findByRole("table");
        const results = within(resultsPanel);
        const nextPage = results.getByRole("button", {name: "Go to next page"});
        const addToInventory = results.getByRole("button", {name: "Add to Inventory"});
        const controls = [
            results.getByDataTest("sc4snmp:discovery-results-pagination"),
            results.getByRole("combobox", {name: /Entry.*All/}),
            results.getByRole("checkbox", {name: "Hide devices already in Inventory"}),
            addToInventory,
            nextPage,
        ];
        controls.slice(1).forEach((control, index) => {
            expect(controls[index].compareDocumentPosition(control)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
        });
        expect(addToInventory.parentElement).toContainElement(nextPage);
        expect(addToInventory.parentElement).toHaveStyle({marginInlineStart: "auto"});
        expect(within(table).getByRole("columnheader", {name: /Last seen/})).toBeInTheDocument();
        expect(within(table).getAllByText("2001:db8::1")).toHaveLength(2);
        expect(within(table).getByText("routers")).toBeInTheDocument();
        expect(within(table).getByText("lab")).toBeInTheDocument();
        expect(within(table).getAllByTitle(lastSeen)[0]).toHaveAttribute("datetime", lastSeen);
        const [, labRow] = within(table).getAllByDataTest("sc4snmp:discovery-result-row");
        const optionalCells = within(labRow).getAllByRole("cell").slice(-3);
        expect(optionalCells.map((cell) => cell.textContent.trim())).toEqual(["", "", ""]);

        fireEvent.click(within(labRow).getByRole("checkbox"));
        expect(screen.getByRole("button", {name: "Add to Inventory"})).not.toHaveAttribute("aria-disabled", "true");
        fireEvent.click(nextPage);
        await screen.findByText("10.0.0.1");
        expect(api.get).toHaveBeenCalledWith("/discovery/results/2/20", {params: {entry: "", hideConfigured: false}});
        expect(screen.getByRole("button", {name: "Add to Inventory"})).toHaveAttribute("aria-disabled", "true");

        fireEvent.click(screen.getByRole("combobox", {name: /Entry.*All/}));
        fireEvent.click(await screen.findByText("retired-lan"));
        expect(await screen.findByText("lab")).toBeInTheDocument();
        expect(api.get).toHaveBeenCalledWith("/discovery/results/count", {params: {entry: "retired-lan", hideConfigured: false}});
        expect(api.get).toHaveBeenCalledWith("/discovery/results/1/20", {params: {entry: "retired-lan", hideConfigured: false}});
        expect(screen.queryByText("10.0.0.1")).not.toBeInTheDocument();
    });

    it("shows an empty state before the first devices are saved", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => (
            Promise.resolve({data: url === "/discovery/results/count" ? 0 : []})
        ));

        await act(async () => renderPage());
        fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"}));

        expect(await screen.findByText("No discovered devices are saved yet.")).toBeInTheDocument();
        expect(screen.queryByRole("button", {name: "Go to next page"})).not.toBeInTheDocument();
        expect(screen.getByRole("button", {name: "Add to Inventory"}).parentElement)
            .toHaveStyle({marginInlineStart: "auto"});
    });

    it.each(["matchedGroup", "host"])("previews and imports the selected results in %s mode", async (mode) => {
        const sightings = [
            {_id: "a", ip: "2001:db8::1", port: "65535", key: "lab", group: "routers", version: "3", matchedGroupActive: true},
            {_id: "b", ip: "192.0.2.2", port: "161", key: "lab", group: "offline", matchedGroupActive: false},
            {_id: "c", ip: "192.0.2.3", port: "161", key: "lab", group: "routers", configured: true},
            {_id: "d", ip: "192.0.2.4", port: "161", key: "lab", group: "routers", matchedGroupActive: true},
        ];
        mockStatus(Promise.resolve({data: {enabled: true}}), (url, config) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["lab"]}); }
            const rows = config.params.hideConfigured ? sightings.filter((row) => !row.configured) : sightings;
            return Promise.resolve({data: url === "/discovery/results/count" ? rows.length : rows});
        });
        let finishImport;
        api.post.mockReturnValue(new Promise((resolve) => { finishImport = resolve; }));
        await act(async () => render(<Manager />));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovery"})));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        expect(screen.getByText("Configured")).toBeInTheDocument();

        await act(async () => fireEvent.click(screen.getByRole("checkbox", {name: "Hide devices already in Inventory"})));
        const params = {entry: "", hideConfigured: true};
        expect(api.get).toHaveBeenCalledWith("/discovery/results/count", {params});
        expect(api.get).toHaveBeenCalledWith("/discovery/results/1/20", {params});
        expect(screen.queryByText("192.0.2.3")).not.toBeInTheDocument();

        const table = screen.getByRole("table");
        fireEvent.click(within(table).getAllByRole("checkbox")[0]);
        fireEvent.click(screen.getByRole("button", {name: "Add to Inventory"}));
        const dialog = await screen.findByRole("dialog", {name: "Add discovered devices to Inventory"});
        const hostRow = within(dialog).getByText("192.0.2.2").closest("tr");
        expect(within(hostRow).getByText("Individual host")).toBeInTheDocument();
        expect(within(dialog).getByRole("radio", {name: "Use matched groups where active"})).toBeChecked();
        expect(within(dialog).getAllByText("Group routers")).toHaveLength(2);
        expect(within(dialog).getByText("poller.usernameSecrets")).toBeInTheDocument();
        expect(within(dialog).getByText("poller.ipv6Enabled")).toBeInTheDocument();
        if (mode === "host") {
            fireEvent.click(within(dialog).getByRole("radio", {name: "Add as individual hosts"}));
            expect(within(dialog).getAllByText("Individual host")).toHaveLength(3);
        }

        const save = within(dialog).getByRole("button", {name: "Add devices"});
        fireEvent.click(save);
        expect(save).toHaveAttribute("aria-disabled", "true");
        fireEvent.click(save);
        expect(api.post).toHaveBeenCalledTimes(1);
        expect(api.post).toHaveBeenCalledWith("/discovery/results/add-to-inventory", {
            targets: [
                {resultId: "a", destination: mode},
                {resultId: "b", destination: "host"},
                {resultId: "d", destination: mode},
            ],
            polling: {walkInterval: 1800, maxOidToProcess: "", profiles: [], smartProfiles: false},
        });

        const addedMessage = mode === "matchedGroup" ? "Added to routers" : "Added as an individual host";
        await act(async () => finishImport({data: {
            added: 1, skipped: 1, failed: 1,
            results: [
                {resultId: "a", address: "2001:db8::1", port: 65535, status: "added", message: addedMessage},
                {resultId: "b", address: "192.0.2.2", port: 161, status: "skipped", message: "Already configured"},
                {resultId: "d", address: null, port: null, status: "failed", message: "Device is no longer available"},
            ],
        }}));
        expect(within(dialog).getByText("1 added, 1 skipped, 1 failed.")).toBeInTheDocument();
        expect(within(dialog).getByText(addedMessage)).toBeInTheDocument();
        expect(within(dialog).getByText("Already configured")).toBeInTheDocument();
        expect(within(dialog).getByText("Device is no longer available")).toBeInTheDocument();
        expect(within(dialog).getByText("192.0.2.4")).toBeInTheDocument();
        expect(api.get.mock.calls.filter(([url, config]) => url === "/discovery/results/count" && config.params.hideConfigured)).toHaveLength(2);

        await act(async () => fireEvent.click(within(dialog).getByRole("button", {name: "Go to Inventory"})));
        expect(screen.getByRole("tab", {name: "Inventory"})).toHaveAttribute("aria-selected", "true");
        expect(api.post).toHaveBeenCalledTimes(1);
    });

    it("defaults to hosts when no selected devices have an active group", async () => {
        const sighting = {_id: "a", ip: "192.0.2.1", port: "161", key: "lab", group: "default_group", version: "2c"};
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["lab"]}); }
            return Promise.resolve({data: url === "/discovery/results/count" ? 1 : [sighting]});
        });
        await act(async () => renderPage());
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        fireEvent.click(within(screen.getByDataTest("sc4snmp:discovery-result-row")).getByRole("checkbox"));
        fireEvent.click(screen.getByRole("button", {name: "Add to Inventory"}));

        const dialog = await screen.findByRole("dialog", {name: "Add discovered devices to Inventory"});
        expect(within(dialog).getByRole("radio", {name: "Add as individual hosts"})).toBeChecked();
        expect(within(dialog).getByText("Individual host")).toBeInTheDocument();
        expect(within(dialog).queryByText("poller.usernameSecrets")).not.toBeInTheDocument();
        expect(within(dialog).queryByText("poller.ipv6Enabled")).not.toBeInTheDocument();
    });

    it("hides host settings and ignores previous host edits when every device goes to a group", async () => {
        const sighting = {_id: "a", ip: "192.0.2.1", port: "161", key: "lab", group: "routers", matchedGroupActive: true};
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["lab"]}); }
            return Promise.resolve({data: url === "/discovery/results/count" ? 1 : [sighting]});
        });
        api.post.mockResolvedValue({data: {added: 0, skipped: 1, failed: 0, results: []}});
        await act(async () => renderPage());
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        fireEvent.click(within(screen.getByDataTest("sc4snmp:discovery-result-row")).getByRole("checkbox"));
        fireEvent.click(screen.getByRole("button", {name: "Add to Inventory"}));

        const dialog = within(await screen.findByRole("dialog", {name: "Add discovered devices to Inventory"}));
        const hostMode = dialog.getByRole("radio", {name: "Add as individual hosts"});
        const groupMode = dialog.getByRole("radio", {name: "Use matched groups where active"});
        const submit = dialog.getByRole("button", {name: "Add devices"});
        expect(dialog.queryByLabelText("Walk Interval (s)")).not.toBeInTheDocument();
        expect(dialog.getByText("Group members use the group’s polling settings.")).toBeInTheDocument();

        fireEvent.click(hostMode);
        fireEvent.change(dialog.getByLabelText("Walk Interval (s)"), {target: {value: "17"}});
        fireEvent.click(submit);
        expect(dialog.getByText(/Walk Interval number must be an integer/)).toBeInTheDocument();
        expect(api.post).not.toHaveBeenCalled();

        fireEvent.click(groupMode);
        expect(dialog.queryByLabelText("Walk Interval (s)")).not.toBeInTheDocument();
        await act(async () => fireEvent.click(submit));
        expect(api.post).toHaveBeenCalledWith("/discovery/results/add-to-inventory", {
            targets: [{resultId: "a", destination: "matchedGroup"}],
            polling: {walkInterval: 1800, maxOidToProcess: "", profiles: [], smartProfiles: false},
        });
    });

    it("refreshes the filtered results when all selected devices are already configured", async () => {
        const sighting = {_id: "a", ip: "192.0.2.1", port: "161", key: "lab"};
        let configured = false;
        mockStatus(Promise.resolve({data: {enabled: true}}), (url, config) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["lab"]}); }
            const rows = configured && config.params.hideConfigured ? [] : [{...sighting, configured}];
            return Promise.resolve({data: url === "/discovery/results/count" ? rows.length : rows});
        });
        api.post.mockImplementation(() => {
            configured = true;
            return Promise.resolve({data: {
                added: 0, skipped: 1, failed: 0,
                results: [{
                    resultId: "a", address: "192.0.2.1", port: 161, status: "skipped",
                    message: "This device is already configured in Inventory.",
                }],
            }});
        });

        await act(async () => renderPage());
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        fireEvent.click(screen.getByRole("combobox", {name: /Entry.*All/}));
        const entry = await screen.findByRole("option", {name: "lab"});
        await act(async () => fireEvent.click(entry));
        await act(async () => fireEvent.click(screen.getByRole("checkbox", {name: "Hide devices already in Inventory"})));

        fireEvent.click(within(screen.getByDataTest("sc4snmp:discovery-result-row")).getByRole("checkbox"));
        fireEvent.click(screen.getByRole("button", {name: "Add to Inventory"}));
        const dialog = within(await screen.findByRole("dialog", {name: "Add discovered devices to Inventory"}));
        api.get.mockClear();

        await act(async () => fireEvent.click(dialog.getByRole("button", {name: "Add devices"})));
        expect(dialog.getByText("0 added, 1 skipped, 0 failed.")).toBeInTheDocument();
        expect(dialog.queryByRole("button", {name: "Go to Inventory"})).not.toBeInTheDocument();
        fireEvent.click(dialog.getByText("Close"));

        const params = {entry: "lab", hideConfigured: true};
        expect(api.get).toHaveBeenCalledWith("/discovery/results/count", {params});
        expect(api.get).toHaveBeenCalledWith("/discovery/results/1/20", {params});
        expect(screen.getByText("No unconfigured devices match this filter.")).toBeInTheDocument();
        expect(screen.queryByText(sighting.ip)).not.toBeInTheDocument();
        expect(screen.getByRole("button", {name: "Add to Inventory"})).toHaveAttribute("aria-disabled", "true");
    });

    it("switches to Discovery entries and opens the add form from Discovered devices", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => (
            Promise.resolve({data: url === "/discovery/results/count" ? 0 : []})
        ));
        await act(async () => render(<Manager />));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovery"})));
        const entriesTab = screen.getByRole("tab", {name: "Discovery entries"});
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        expect(entriesTab).toHaveAttribute("aria-selected", "false");

        fireEvent.click(screen.getByRole("button", {name: "Add network"}));

        expect(await screen.findByRole("dialog", {name: "Add network"})).toBeInTheDocument();
        expect(entriesTab).toHaveAttribute("aria-selected", "true");
    });
});
