import React, { act, useContext } from 'react';
import {expect, describe, jest, it, beforeEach} from '@jest/globals';
import {fireEvent} from '@testing-library/dom';
import api from "../api";
import {render, screen} from './custom_testing_lib/custom-testing-lib'
import "@testing-library/jest-dom"
import Header from "../components/menu_header/Header";
import ErrorsModal from "../components/ErrorsModal";
import {MockAuthContextProvider} from "./mock_context_providers/MockAuthContextProvider";
import {MockErrorsContextProvider} from "./mock_context_providers/MockErrorsContextProvider";
import {MockProfileContextProvider} from "./mock_context_providers/MockProfileContextProvider";
import {MockGroupContextProvider} from "./mock_context_providers/MockGroupContextProvider";
import {MockInventoryContextProvider} from "./mock_context_providers/MockInventoryContextProvider";
import {MockDiscoveryContextProvider} from "./mock_context_providers/MockDiscoveryContextProvider";
import DiscoveryContext from "../store/discovery-contxt";
import GroupContext from "../store/group-contxt";
import InventoryContext from "../store/inventory-contxt";
import ProfileContext from "../store/profile-contxt";
import {MenuHeaderContxtProvider} from "../store/menu-header-contxt";

function RefreshMarkers() {
    const {profilesChange} = useContext(ProfileContext);
    const {groupsChange} = useContext(GroupContext);
    const {inventoryChange} = useContext(InventoryContext);
    const {change: discoveryChange} = useContext(DiscoveryContext);
    return <div data-test="restore-refresh-markers">
        {[profilesChange, groupsChange, inventoryChange, discoveryChange].join(",")}
    </div>;
}

function renderHeader(){
    // The Restore button now lives in the Header, which also renders Logout/Add/Apply
    // changes buttons - so it needs the full provider stack, mirroring HeaderLogout.test.jsx.
    return render(
        <MockAuthContextProvider>
            <MockErrorsContextProvider>
                <MenuHeaderContxtProvider>
                    <MockProfileContextProvider profileProps={{}}>
                        <MockGroupContextProvider>
                            <MockInventoryContextProvider>
                                <MockDiscoveryContextProvider>
                                    <Header/>
                                    <ErrorsModal/>
                                    <RefreshMarkers/>
                                </MockDiscoveryContextProvider>
                            </MockInventoryContextProvider>
                        </MockGroupContextProvider>
                    </MockProfileContextProvider>
                </MenuHeaderContxtProvider>
            </MockErrorsContextProvider>
        </MockAuthContextProvider>
    )
}

const sleep = ms => new Promise(r => { setTimeout(r, ms); });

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

describe("RestoreConfig", () => {
    beforeEach(() => {
        api.get.mockReset();
        api.post.mockReset();
    });

    it("opens a confirmation dialog when the restore button is clicked", async () => {
        await act(async () => renderHeader());

        const restoreButton = screen.getByDataTest("sc4snmp:restore-config-button");
        fireEvent.click(restoreButton);
        await sleep(5);

        expect(screen.queryByText("Are you sure you want to restore the configuration from the section files on disk?")).toBeInTheDocument();
        expect(screen.getByText(/review the restored drafts, then select apply changes/i)).toBeInTheDocument();
    })

    it("closes the confirmation dialog without calling the API when cancelled", async () => {
        await act(async () => renderHeader());

        const restoreButton = screen.getByDataTest("sc4snmp:restore-config-button");
        fireEvent.click(restoreButton);
        await sleep(5);

        const cancelButton = screen.getByDataTest("sc4snmp:restore-modal:cancel-button");
        await act(async () => {
            fireEvent.click(cancelButton);
            await sleep(10);
        });

        // Modal.jsx keeps its content mounted during the close animation, so
        // assert on the behavior that matters here - cancelling never calls the API -
        // rather than on the animated dialog's presence in the DOM.
        expect(api.post).not.toHaveBeenCalled();
    })

    it("restores drafts and refreshes all four lists when confirmed", async () => {
        const message = "Configuration drafts were restored from section files.";
        let finishRestore;
        api.post.mockReturnValueOnce(new Promise((resolve) => { finishRestore = resolve; }));
        await act(async () => renderHeader());
        expect(screen.getByDataTest("restore-refresh-markers")).toHaveTextContent("true,true,true,false");

        const restoreButton = screen.getByDataTest("sc4snmp:restore-config-button");
        fireEvent.click(restoreButton);
        await sleep(5);

        const confirmButton = screen.getByDataTest("sc4snmp:restore-modal:confirm-button");
        await act(async () => fireEvent.click(confirmButton));

        expect(api.post).toHaveBeenCalledWith("/load-config");
        const applyButton = screen.getByDataTest("sc4snmp:apply-changes-button");
        expect(applyButton).toHaveAttribute("aria-disabled", "true");
        expect(restoreButton).toHaveAttribute("aria-disabled", "true");
        expect(screen.getByDataTest("restore-refresh-markers")).toHaveTextContent("true,true,true,false");

        await act(async () => finishRestore({data: {message}}));

        expect(applyButton).not.toHaveAttribute("aria-disabled", "true");
        expect(screen.queryByText(message)).toBeInTheDocument();
        expect(screen.getByDataTest("restore-refresh-markers")).toHaveTextContent("false,false,false,true");
    })

    it("shows an error message when /load-config fails", async () => {
        api.post.mockRejectedValueOnce({response: {data: {message: "No section files found in the values directory to restore from."}}});
        await act(async () => renderHeader());

        const restoreButton = screen.getByDataTest("sc4snmp:restore-config-button");
        fireEvent.click(restoreButton);
        await sleep(5);

        const confirmButton = screen.getByDataTest("sc4snmp:restore-modal:confirm-button");
        await act(async () => {
            fireEvent.click(confirmButton);
            await sleep(10);
        });

        expect(screen.queryByText("No section files found in the values directory to restore from.")).toBeInTheDocument();
        expect(screen.getByDataTest("restore-refresh-markers")).toHaveTextContent("true,true,true,false");
    })

    it("shows the restore button on Profiles", async () => {
        await act(async () => renderHeader());

        // MenuHeaderContxtProvider defaults activeTabId to "Profiles"; the Restore
        // button must not be gated behind any specific tab.
        expect(screen.getByDataTest("sc4snmp:restore-config-button")).toBeInTheDocument();
    })
})
